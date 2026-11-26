// Angular import
import { Component, HostListener, inject } from '@angular/core';
import { Router, RouterOutlet } from '@angular/router';

// project import
import { SpinnerComponent } from './theme/shared/components/spinner/spinner.component';
import { AuthService } from '../app/demo/Services/auth.service';
import { ServiceUnavailableComponent } from '../app/ServiceUnavailableComponent';
import { ChatbotWidgetComponent } from './theme/layout/admin/chatbot/chatbot-widget.component';

@Component({
  selector: 'app-root',
  templateUrl: './app.component.html',
  styleUrls: ['./app.component.scss'],
  imports: [RouterOutlet, SpinnerComponent, ServiceUnavailableComponent, ChatbotWidgetComponent]
})
export class AppComponent {
  title = 'SureShift';
  public authService = inject(AuthService);
  private router = inject(Router);

  get isLoginPage(): boolean {
    return this.router.url.split(/[;?#]/, 1)[0].replace(/\/+$/, '') === '/login';
  }

  onLogout() {
    this.authService.logout();
  }

  @HostListener('window:pageshow', ['$event'])
  onPageShow(event: PageTransitionEvent): void {
    if (event.persisted && !this.authService.isLoggedIn()) {
      this.router.navigate(['/login'], { replaceUrl: true });
    }
  }
}
