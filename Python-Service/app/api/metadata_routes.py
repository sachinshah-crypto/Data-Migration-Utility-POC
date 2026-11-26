import logging
from typing import List, Dict, Any, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.api.dependencies.auth import get_current_user
from app.services.crm_service import CrmService
from app.services.crm_metadata_service import CrmMetadataService
from app.services.crm_query_service import CrmQueryService
from app.services.ai_services import LocalAiService
from app.services.mapping_suggestions import fast_mapping_stage
from app.services.id_mapping_service import IdMappingService
from app.services.parent_scope_service import ParentScopeService, ParentScopeError, ScopeContext

logger = logging.getLogger(__name__)
router = APIRouter()

PREVIEW_MAX_SCOPE_STATEMENTS = 25  # cap on Id-chunk statements a single Preview click may run

# =========================================================
# FETCH OBJECTS DYNAMICALLY (With Silent Token Refresh)
# =========================================================
@router.get("/api/metadata/{crm_id}/objects")
async def get_crm_objects(crm_id: str, role: str = "source", current_user = Depends(get_current_user)):
    crm_lower = crm_id.lower()

    creds = CrmService.get_active_crm_credentials(current_user.id, crm_lower, role)

    async def _fetch(token):
        if crm_lower == "salesforce":
            return await CrmMetadataService.fetch_salesforce_objects(token, creds.get("instance_url"))
        elif crm_lower == "zendesk":
            return await CrmMetadataService.fetch_zendesk_objects(token, creds.get("subdomain"))
        elif crm_lower == "zoho":
            return await CrmMetadataService.fetch_zoho_objects(token, creds.get("api_domain"))
        elif crm_lower == "hubspot":
            return await CrmMetadataService.fetch_hubspot_objects(token, creds.get("api_domain", "https://api.hubapi.com"))
        else:
            raise HTTPException(status_code=400, detail="Unsupported CRM")

    try:
        return await _fetch(creds["access_token"])
    except HTTPException as e:
        if e.status_code == 401:
            new_token = await CrmService.refresh_crm_token(current_user.id, crm_lower, role)
            return await _fetch(new_token)
        raise e

# =========================================================
# FETCH FIELDS DYNAMICALLY (With Silent Token Refresh)
# =========================================================
@router.get("/api/metadata/{crm_id}/fields/{object_name}")
async def get_crm_fields(crm_id: str, object_name: str, role: str = "source", current_user = Depends(get_current_user)):
    crm_lower = crm_id.lower()
    creds = CrmService.get_active_crm_credentials(current_user.id, crm_lower, role)

    async def _fetch(token):
        if crm_lower == "salesforce":
            return await CrmMetadataService.fetch_salesforce_fields(token, creds.get("instance_url"), object_name)
        elif crm_lower == "zendesk":
            return await CrmMetadataService.fetch_zendesk_fields(token, creds.get("subdomain"), object_name)
        elif crm_lower == "zoho":
            return await CrmMetadataService.fetch_zoho_fields(token, creds.get("api_domain"), object_name)
        elif crm_lower == "hubspot":
            return await CrmMetadataService.fetch_hubspot_fields(token, creds.get("api_domain", "https://api.hubapi.com"), object_name)
        else:
            raise HTTPException(status_code=400, detail="Unsupported CRM")

    try:
        return await _fetch(creds["access_token"])
    except HTTPException as e:
        if e.status_code == 401:
            new_token = await CrmService.refresh_crm_token(current_user.id, crm_lower, role)
            return await _fetch(new_token)
        raise e

# =========================================================
# RUN PREVIEW QUERY DYNAMICALLY (With Silent Token Refresh)
# =========================================================
class PreviewFilterPayload(BaseModel):
    crmId: str
    objectName: str
    query: str = ""
    headers: List[str] = Field(default_factory=list)
    limit: int = 5
    role: str = "source"
    migrationTimeFilter: Optional[Dict[str, Any]] = None 
    targetCrmId: str = ""   # required only when the query uses {{MIGRATED:<Object>}}

@router.post("/api/metadata/preview-filter")
async def get_filtered_preview(payload: PreviewFilterPayload, current_user = Depends(get_current_user)):
    crm_id = payload.crmId.lower()
    obj_name = payload.objectName
    query = payload.query.strip()
    headers_list = payload.headers
    limit = payload.limit
    role = payload.role

    if not obj_name:
        raise HTTPException(status_code=400, detail="Object name is required.")

    creds = CrmService.get_active_crm_credentials(current_user.id, crm_id, role)

    scoped_queries: Optional[List[str]] = None   # one statement per combination of parent-Id chunks
    scope_limit: Optional[int] = None            # the user's own trailing LIMIT, if any
    if ParentScopeService.has_scope(query):
        if not payload.targetCrmId:
            raise HTTPException(status_code=400, detail="targetCrmId is required when the query uses {{MIGRATED:<Object>}}.")
        tgt = CrmService.get_active_crm_credentials(current_user.id, payload.targetCrmId.lower(), "target")
        try:
            scoped_queries, scope_limit, _ = ParentScopeService.expand(query, ScopeContext(
                current_user.id, crm_id, payload.targetCrmId,
                creds.get("instance_url") or creds.get("api_domain") or creds.get("subdomain"),
                tgt.get("instance_url") or tgt.get("api_domain") or tgt.get("subdomain"),
            ))
        except ParentScopeError as exc:
            raise HTTPException(status_code=400, detail=str(exc))
        query = scoped_queries[0]

    async def _scoped_preview():
        """With several parents (e.g. Account AND Contact) the first Id-chunk combination can legitimately be
        empty while a later one has rows, so walk the combinations until the preview limit is filled."""
        eff_limit = scope_limit if scope_limit else limit
        records, seen_ids, first_used, ran = [], set(), None, 0
        for q in scoped_queries[:PREVIEW_MAX_SCOPE_STATEMENTS]:
            if len(records) >= eff_limit:
                break
            ran += 1
            res = await CrmQueryService.execute_salesforce_query(
                creds, obj_name, q, headers_list, eff_limit - len(records), payload.migrationTimeFilter
            )
            first_used = first_used or res.get("queryUsed")
            for row in res.get("records", []):
                rid = row.get("Id") if isinstance(row, dict) else None
                if rid is not None:
                    if rid in seen_ids:
                        continue
                    seen_ids.add(rid)
                records.append(row)
        used = first_used or query
        if ran < len(scoped_queries) and len(records) < eff_limit:
            used += f"  /* preview checked {ran} of {len(scoped_queries)} chunk(s); the full run checks all of them */"
        elif len(scoped_queries) > 1:
            used += f"  /* +{len(scoped_queries) - 1} more chunk(s) in the full run */"
        return {"records": records[:eff_limit], "queryUsed": used}

    async def _fetch(token):
        creds["access_token"] = token

        if scoped_queries and crm_id == "salesforce":
            return await _scoped_preview()

        if crm_id == "salesforce":
            return await CrmQueryService.execute_salesforce_query(creds, obj_name, query, headers_list, limit,payload.migrationTimeFilter)
        elif crm_id == "zendesk":
            return await CrmQueryService.execute_zendesk_query(creds, obj_name, query, limit, payload.migrationTimeFilter)
        elif crm_id == "zoho":
            return await CrmQueryService.execute_zoho_query(creds, obj_name, query, headers_list, limit,payload.migrationTimeFilter)
        elif crm_id == "hubspot":
            return await CrmQueryService.execute_hubspot_query(creds, obj_name, query, headers_list, limit, payload.migrationTimeFilter)
        else:
            raise HTTPException(status_code=400, detail="Unsupported CRM Engine")

    try:
        return await _fetch(creds["access_token"])
    except HTTPException as e:
        if e.status_code == 401:
            new_token = await CrmService.refresh_crm_token(current_user.id, crm_id, role)
            return await _fetch(new_token)
        raise e

# =========================================================
# MIGRATED PARENTS (drives "connected object" query suggestions)
# =========================================================
@router.get("/api/metadata/migrated-parents")
async def get_migrated_parents(sourceCrm: str, targetCrm: str, current_user = Depends(get_current_user)):
    """{ "parents": { "Account": 5, ... } } -- objects already migrated for this CRM + org pair."""
    src = CrmService.get_active_crm_credentials(current_user.id, sourceCrm.lower(), "source")
    tgt = CrmService.get_active_crm_credentials(current_user.id, targetCrm.lower(), "target")
    inst = lambda c: c.get("instance_url") or c.get("api_domain") or c.get("subdomain")
    counts = IdMappingService.get_mapped_counts(current_user.id, sourceCrm, targetCrm, inst(src), inst(tgt))
    return {"parents": counts}

# =========================================================
# HIGH-SPEED HYBRID AI AUTO-MAPPING WITH TOKEN ALIGNMENT
# =========================================================

class FieldMeta(BaseModel):
    name: str
    type: str = "string"

class AiAutoMapPayload(BaseModel):
    sourceFields: List[FieldMeta]
    targetFields: List[FieldMeta]

@router.post("/api/metadata/ai-auto-map")
async def ai_auto_map_fields(payload: AiAutoMapPayload, current_user = Depends(get_current_user)):
    """
    Advanced Token-Heuristic Pipeline. Instantly resolves field layouts using
    in-memory word mechanics, leaving only deep semantic anomalies for the local SLM.
    """
    try:
        source_fields = [f.model_dump() for f in payload.sourceFields]
        raw_target_fields = [f.model_dump() for f in payload.targetFields]

        if not source_fields or not raw_target_fields:
            raise HTTPException(status_code=400, detail="Both sourceFields and targetFields arrays are required.")

        final_mappings, unmapped_source, target_fields = fast_mapping_stage(source_fields, raw_target_fields)

        logger.info(
            "[HYBRID ENGINE] Resolved %d fields via fast token algorithms; %d remain for local SLM.",
            len(final_mappings), len(unmapped_source)
        )

        if unmapped_source:
            mapped_target_names = [m["targetField"] for m in final_mappings if "targetField" in m]

            minimized_target = [
                {"name": f.get("name"), "type": f.get("type", "string")}
                for f in target_fields
                if f.get("name") not in mapped_target_names
            ]

            CHUNK_SIZE = 10
            source_chunks = [unmapped_source[i:i + CHUNK_SIZE] for i in range(0, len(unmapped_source), CHUNK_SIZE)]

            for index, chunk in enumerate(source_chunks):
                logger.debug("[AI BATCH] Running local inference on batch %d...", index + 1)
                res = await LocalAiService.generate_mapping(chunk, minimized_target)

                if isinstance(res, dict) and "mappings" in res:
                    final_mappings.extend(res["mappings"])

        logger.info("[HYBRID ENGINE] Complete: returning %d mappings.", len(final_mappings))
        return {"mappings": final_mappings}

    except HTTPException:
        raise
    except Exception as e:
        logger.exception("AI auto-map route crashed")
        raise HTTPException(status_code=500, detail="Internal Server Error while generating field mappings.")