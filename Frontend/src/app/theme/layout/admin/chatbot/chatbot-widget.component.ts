import { CommonModule } from '@angular/common';
import { ChangeDetectorRef, Component, ElementRef, HostListener, OnDestroy, inject } from '@angular/core';
import { FormsModule } from '@angular/forms';
import { HttpErrorResponse } from '@angular/common/http';
import { Router } from '@angular/router';
import { Subscription, TimeoutError } from 'rxjs';
import { ChatbotApiService, ChatbotContextService, ChatMappingSuggestion, ChatMessagePayload } from 'src/app/services/chatbot.service';

interface ChatMessage extends ChatMessagePayload {
  pageKey?: string;
  mappingSuggestions?: ChatMappingSuggestion[];
  requiredTargetFields?: Array<{ name: string; label: string; mapped: boolean }>;
}

@Component({
  selector: 'app-chatbot-widget',
  standalone: true,
  imports: [CommonModule, FormsModule],
  templateUrl: './chatbot-widget.component.html',
  styleUrl: './chatbot-widget.component.scss'
})
export class ChatbotWidgetComponent implements OnDestroy {
  private readonly chatbotApi = inject(ChatbotApiService);
  private readonly chatbotContext = inject(ChatbotContextService);
  private readonly router = inject(Router);
  private readonly changeDetector = inject(ChangeDetectorRef);
  private readonly host = inject(ElementRef<HTMLElement>);
  private readonly subscriptions = new Subscription();

  isOpen = false;
  isSending = false;
  draft = '';
  chatError = '';
  messages: ChatMessage[] = [
    {
      role: 'assistant',
      content: 'Ask me what to do on this page, how to migrate, or about a mapping or error.'
    }
  ];

  get currentPage(): { key: string; title: string } {
    return this.chatbotApi.getPageContext(this.router.url);
  }

  get pagePromptSuggestions(): string[] {
    const mapping = this.chatbotContext.currentMappingContext;
    const sourceObject = mapping?.sourceObject || 'source object';
    const targetObject = mapping?.targetObject || 'target object';
    const promptsByPage: Record<string, string[]> = {
      mapping: [
        `Is ${sourceObject} to ${targetObject} a safe object mapping?`,
        `Show required target fields for ${targetObject}.`,
        'What relationships and automations should I validate?',
        'Which target fields are read-only and should not be mapped?',
        'How should I match picklist values before migrating?',
        'How do I preserve parent and child record relationships?',
        'Which external ID should I use for upsert?',
        'What should I test in a Salesforce sandbox first?',
        'How can I identify duplicate records before migration?'
      ],
      validation: [
        'What do these validation results mean?',
        'Which required fields or values should I fix first?',
        'What should I check before validating again?',
        'How do I fix duplicate record errors?',
        'How can I resolve invalid picklist values?',
        'Which field type or length mismatches should I check?',
        'What does validation not check against the live CRM?',
        'How should I handle invalid date or email values?',
        'When should I run validation again?'
      ],
      connections: [
        'Which Salesforce org should I connect?',
        'What permissions should the integration user have?',
        'How can I verify this connection safely?',
        'Should I use a production or sandbox connection?',
        'What is the safest way to authorize the integration?',
        'How can I confirm the connected user has field access?',
        'What should I check if authentication fails?',
        'How should I test the connection before migration?',
        'What connection details should I never share in chat?'
      ],
      'migration-queue': [
        'Which objects should migrate first?',
        'What should I verify before starting this migration?',
        'How should I handle a failed migration job?',
        'Which operation mode should I use: insert, update, or upsert?',
        'How do I preserve parent-child relationships during migration?',
        'What should I review before retrying a job?',
        'How can I reduce automation issues during a bulk migration?',
        'When should I use a sandbox test run?',
        'How do I check whether the migration completed successfully?'
      ],
      history: [
        'What does this migration status mean?',
        'What should I check before retrying failed records?',
        'How can I compare successful and failed records?',
        'How do I understand this error group?',
        'What should I fix before retrying the failed rows?',
        'How can I tell whether records were created or updated?',
        'Which counts should I compare after migration?',
        'How do I avoid retrying records that already succeeded?',
        'What should I verify in the audit report?'
      ],
      documentation: [
        'How should I map Salesforce fields?',
        'Which object relationships should I preserve?',
        'How should I test Flows and automations?',
        'How do I choose a stable external ID for upsert?',
        'What Salesforce field types need special handling?',
        'How should I migrate parent and child objects?',
        'What should I check before a production cutover?',
        'How can I diagnose a failed migration?',
        'Which data should I validate before importing?'
      ],
      other: [
        'How should I plan a CRM migration?',
        'What should I validate before importing records?',
        'How do Salesforce Flows affect a migration?',
        'Which CRM objects should I migrate first?',
        'How do I choose a safe upsert key?',
        'How should I handle duplicate records?',
        'What should I test in a sandbox before cutover?',
        'How do I preserve relationships between records?',
        'What should I do after a migration fails?'
      ]
    };
    const page = this.currentPage;
    const askedPrompts = new Set(
      this.messages
        .filter((message) => message.role === 'user' && message.pageKey === page.key)
        .map((message) => message.content.trim().toLocaleLowerCase())
    );

    return (promptsByPage[page.key] || promptsByPage['other'])
      .filter((prompt) => !askedPrompts.has(prompt.toLocaleLowerCase()))
      .slice(0, 3);
  }

  toggle(): void {
    this.isOpen = !this.isOpen;
  }

  close(): void {
    this.isOpen = false;
  }

  askAboutSuggestion(suggestion: ChatMappingSuggestion): void {
    if (this.isSending || this.draft.trim()) return;
    this.draft = `Why is ${suggestion.sourceField} suggested for required field ${suggestion.targetField}?`;
    this.send();
  }

  askPrompt(prompt: string): void {
    if (this.isSending || this.draft.trim()) return;
    this.draft = prompt;
    this.send();
  }

  @HostListener('document:click', ['$event'])
  closeOnOutsideClick(event: MouseEvent): void {
    if (this.isOpen && event.target instanceof Node && !this.host.nativeElement.contains(event.target)) {
      this.close();
    }
  }

  handleEnter(event: Event): void {
    if (event instanceof KeyboardEvent && event.shiftKey) return;
    event.preventDefault();
    this.send();
  }

  send(): void {
    const message = this.draft.trim();
    if (!message || this.isSending) return;

    const page = this.currentPage;
    this.messages.push({ role: 'user', content: message, pageKey: page.key });
    this.draft = '';
    this.chatError = '';
    this.isSending = true;

    const history = this.messages.slice(-3, -1).map(({ role, content }) => ({ role, content: content.slice(-400) }));
    const mappingContext = page.key === 'mapping' ? this.chatbotContext.currentMappingContext : null;
    const runId = page.key === 'mapping' ? this.chatbotContext.currentRunId : null;
    this.subscriptions.add(
      this.chatbotApi.sendMessage(message, history, page, runId, mappingContext).subscribe({
        next: (response) => {
          this.messages.push({
            role: 'assistant',
            content: response.reply,
            mappingSuggestions: response.mappingSuggestions || [],
            requiredTargetFields: response.requiredTargetFields || []
          });
          this.isSending = false;
          this.changeDetector.detectChanges();
        },
        error: (error: unknown) => {
          this.chatError = this.errorMessage(error, 'The assistant could not respond.');
          this.isSending = false;
          this.changeDetector.detectChanges();
        }
      })
    );
  }

  clearConversation(): void {
    this.messages = [
      {
        role: 'assistant',
        content: 'Ask me what to do on this page, how to migrate, or about a mapping or error.'
      }
    ];
    this.chatError = '';
  }

  ngOnDestroy(): void {
    this.subscriptions.unsubscribe();
  }

  private errorMessage(error: unknown, fallback: string): string {
    if (error instanceof TimeoutError) {
      return 'The assistant timed out. Check that local Ollama is running and try again.';
    }
    if (error instanceof HttpErrorResponse) {
      const detail = error.error?.detail;
      if (typeof detail === 'string') return detail;
      if (detail && typeof detail.message === 'string') return detail.message;
      if (error.status === 401) return 'Your session is not authenticated. Sign in again and reopen the assistant.';
      if (error.status === 503) return 'Local Ollama is unavailable. Start it and ensure the chat model is installed.';
      if (error.status >= 500) return 'The chat service returned an error. Please try again.';
    }
    return fallback;
  }
}
