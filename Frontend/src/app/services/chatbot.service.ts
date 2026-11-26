import { Injectable, inject } from '@angular/core';
import { HttpClient, HttpHeaders } from '@angular/common/http';
import { BehaviorSubject, Observable, timeout } from 'rxjs';
import { environment } from 'src/environments/environment';
import { AuthService } from 'src/app/demo/Services/auth.service';

export interface ChatMappingSuggestion {
  sourceField: string;
  targetField: string;
  confidence: number;
}

export interface ChatRequiredField {
  name: string;
  label: string;
  mapped: boolean;
}

export interface ChatFieldContext {
  name: string;
  label?: string;
  type?: string;
  description?: string;
  required?: boolean;
  referenceTo?: string[];
}

export interface ChatFieldMapping {
  sourceField: string;
  targetField: string;
  relationalExtIdField?: string;
  parentObjectName?: string;
}

export interface ChatMappingContext {
  sourceCrm: string;
  targetCrm: string;
  sourceObject: string;
  targetObject: string;
  sourceFields: ChatFieldContext[];
  targetFields: ChatFieldContext[];
  mappings: ChatFieldMapping[];
}

export interface ChatPageContext {
  key: string;
  title: string;
}

export interface ChatMessagePayload {
  role: 'user' | 'assistant';
  content: string;
}

export interface ChatResponse {
  reply: string;
  mappingSuggestions: ChatMappingSuggestion[];
  requiredTargetFields: ChatRequiredField[];
}

@Injectable({ providedIn: 'root' })
export class ChatbotContextService {
  private readonly contextSubject = new BehaviorSubject<ChatMappingContext | null>(null);
  readonly mappingContext$ = this.contextSubject.asObservable();
  private runId: string | null = null;

  get currentMappingContext(): ChatMappingContext | null {
    return this.contextSubject.value;
  }

  setMappingContext(context: ChatMappingContext): void {
    this.contextSubject.next(context);
  }

  clearMappingContext(): void {
    this.contextSubject.next(null);
  }

  get currentRunId(): string | null {
    return this.runId;
  }

  setRunId(runId: string | null): void {
    this.runId = runId;
  }
}

@Injectable({ providedIn: 'root' })
export class ChatbotApiService {
  private readonly http = inject(HttpClient);
  private readonly authService = inject(AuthService);
  private readonly baseUrl = environment.apiUrl ? `${environment.apiUrl}/api` : 'http://localhost:8000/api';

  sendMessage(
    message: string,
    history: ChatMessagePayload[],
    page: ChatPageContext,
    runId: string | null,
    mappingContext: ChatMappingContext | null
  ): Observable<ChatResponse> {
    const token = this.authService.currentUser();
    const headers =
      token && token !== 'null' && token !== 'undefined' ? new HttpHeaders({ Authorization: `Bearer ${token}` }) : new HttpHeaders();

    return this.http
      .post<ChatResponse>(
        `${this.baseUrl}/chat`,
        {
          message,
          history,
          pageKey: page.key,
          runId,
          sourceCrm: mappingContext?.sourceCrm || '',
          targetCrm: mappingContext?.targetCrm || '',
          sourceObject: mappingContext?.sourceObject || '',
          targetObject: mappingContext?.targetObject || '',
          sourceFields: mappingContext?.sourceFields || [],
          targetFields: mappingContext?.targetFields || [],
          mappings: mappingContext?.mappings || []
        },
        { headers }
      )
      .pipe(timeout({ first: 45000 }));
  }

  getPageContext(url: string): ChatPageContext {
    const path = url.split(/[?#]/, 1)[0].replace(/\/+$/, '');
    const pageByPath: Record<string, ChatPageContext> = {
      '/connection': { key: 'connections', title: 'Connections' },
      '/data-import': { key: 'migration-queue', title: 'Migration Queue' },
      '/data-validation': { key: 'validation', title: 'Data Validation' },
      '/api-mapping': { key: 'mapping', title: 'Object Mapping' },
      '/migration-docs': { key: 'documentation', title: 'Migration Documentation' },
      '/migration-history': { key: 'history', title: 'Migration History' }
    };
    return pageByPath[path] || { key: 'other', title: 'SureShift' };
  }
}
