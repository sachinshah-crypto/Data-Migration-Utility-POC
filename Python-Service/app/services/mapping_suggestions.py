import difflib
import re
from typing import Any, Dict, List, Optional, Tuple


_RESTRICTED_TARGETS = {
    "id", "hs_object_id", "url",
    "createddate", "lastmodifieddate", "createdbyid", "lastmodifiedbyid", "systemmodstamp",
    "hs_createdate", "hs_lastmodifieddate", "createdate", "archived",
    "created_at", "updated_at", "submitter_id",
    "created_time", "modified_time", "created_by", "modified_by", "$state", "$process_flow",
    "createdat", "updatedat", "updateddate", "deleted",
}


def normalize_field_name(name: str) -> str:
    if not name:
        return ""
    return re.sub(r"[^a-zA-Z0-9]", "", name).lower()


def tokenize_field(name: str) -> set:
    if not name:
        return set()
    first_split = re.sub(r"(.)([A-Z][a-z]+)", r"\1 \2", name)
    camel_split = re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", first_split)
    words = re.sub(r"[^a-zA-Z0-9]", " ", camel_split).lower().split()
    roots = []
    for word in words:
        if word.endswith("ing"):
            word = word[:-3]
        elif word.endswith("ed"):
            word = word[:-2]
        elif word.endswith("tion"):
            word = word[:-4]
        roots.append(word[:4] if len(word) > 3 else word)
    return set(roots)


def fast_mapping_stage(
    source_fields: List[Dict[str, Any]],
    raw_target_fields: List[Dict[str, Any]],
    existing_mappings: Optional[List[Dict[str, str]]] = None,
    required_targets_only: bool = False,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, str]], List[Dict[str, Any]]]:
    """Return exact/token/fuzzy suggestions without loading an embedding model."""
    existing_mappings = existing_mappings or []
    mapped_source_fields = {item["sourceField"] for item in existing_mappings}
    claimed_target_fields = {item["targetField"] for item in existing_mappings}
    target_fields = [
        target for target in raw_target_fields
        if target.get("name", "").lower() not in _RESTRICTED_TARGETS
        and target.get("type", "").lower() not in ("reference", "id")
        and target.get("name") not in claimed_target_fields
        and (not required_targets_only or target.get("required", False))
    ]
    source_fields = [
        source for source in source_fields
        if source.get("type", "").lower() not in ("reference", "id")
        and source.get("name") not in mapped_source_fields
    ]
    target_lookup = {}
    for target in target_fields:
        for alias in (target.get("name"), target.get("label")):
            normalized_alias = normalize_field_name(alias)
            if normalized_alias:
                target_lookup.setdefault(normalized_alias, target.get("name"))
    target_by_name = {target.get("name"): target for target in target_fields}
    target_tokens = [
        {
            "name": target.get("name"),
            "tokens": tokenize_field(f"{target.get('name', '')} {target.get('label', '')}"),
        }
        for target in target_fields
    ]

    mappings = []
    unmapped_source = []
    for source in source_fields:
        source_name = source.get("name")
        source_type = source.get("type", "string")
        source_aliases = (source_name, source.get("label"))
        exact_target = next(
            (
                target_lookup.get(normalize_field_name(alias))
                for alias in source_aliases
                if normalize_field_name(alias) in target_lookup
            ),
            None,
        )
        source_tokens = tokenize_field(f"{source_name} {source.get('label', '')}")
        exact_meta = target_by_name.get(exact_target, {})
        if exact_target and source_type == exact_meta.get("type", "string"):
            mappings.append({
                "sourceField": source_name,
                "targetField": exact_target,
                "confidence": 1.0,
            })
            continue

        best_token_match = None
        max_overlap = 0
        for target in target_tokens:
            target_meta = target_by_name.get(target["name"], {})
            if source_type != target_meta.get("type", "string"):
                continue
            overlap = len(source_tokens.intersection(target["tokens"]))
            if overlap > max_overlap:
                max_overlap = overlap
                best_token_match = target["name"]
        if max_overlap >= 2 and best_token_match:
            mappings.append({
                "sourceField": source_name,
                "targetField": best_token_match,
                "confidence": 0.85,
            })
            continue

        close_matches = difflib.get_close_matches(
            f"{source_name} {source.get('label', '')}",
            [f"{target.get('name', '')} {target.get('label', '')}" for target in target_fields],
            n=1,
            cutoff=0.75,
        )
        if close_matches:
            target_index = next(
                index
                for index, target in enumerate(target_fields)
                if f"{target.get('name', '')} {target.get('label', '')}" == close_matches[0]
            )
            target_meta = target_fields[target_index]
            if source_type == target_meta.get("type", "string"):
                mappings.append({
                    "sourceField": source_name,
                    "targetField": target_meta.get("name"),
                    "confidence": 0.75,
                })
                continue
        unmapped_source.append({"name": source_name, "type": source_type})

    return mappings, unmapped_source, target_fields
