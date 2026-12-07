import { HomePage } from "./pages/public/home.js";
import {
  FeaturesPage, IndicatorsPage, AiSignalsPage, StrategiesPage, ScannerPage,
  PricingPage, BrokersPage, AboutPage, ContactPage, FaqPage,
} from "./pages/public/marketing.js";
import { TermsPage, PrivacyPage, RiskDisclosurePage } from "./pages/public/legal.js";
import { LoginPage, RegisterPage, ForgotPasswordPage, ResetPasswordPage } from "./pages/public/auth.js";
import { OverviewPage, SignalsPage, SignalDetailPage } from "./pages/app/overview.js";
import { PositionsPage, HistoryPage, PortfolioPage, WatchlistPage, AnalyticsPage } from "./pages/app/trading.js";
import { ChartsPage, IndicatorLibraryPage, AppScannerPage, StrategyExplorerPage, BacktestingPage, DiagnosticsPage } from "./pages/app/research.js";
import { ProfilePage, SettingsPage, NotFoundPage } from "./pages/app/modules.js";
import { BrokerLinkingPage } from "./pages/app/broker.js";
import { CashbackPage, WalletPage, WithdrawalsPage } from "./pages/app/finance.js";
import { ReferralsPage, PartnerPage } from "./pages/app/growth.js";
import { NotificationsPage } from "./pages/app/notifications.js";
import {
  AdminPage, AdminUsersPage, AdminBrokersPage, AdminAuditPage,
} from "./pages/app/admin.js";

export const routes = [
  /* ---------------- public ---------------- */
  { path: "/", shell: "public", title: "Rules-based NSE signal terminal", view: () => HomePage() },
  { path: "/features", shell: "public", title: "Features", view: () => FeaturesPage() },
  { path: "/trading-indicators", shell: "public", title: "Trading indicators", view: () => IndicatorsPage() },
  { path: "/ai-signals", shell: "public", title: "AI signals", view: () => AiSignalsPage() },
  { path: "/strategies", shell: "public", title: "Strategies", view: () => StrategiesPage() },
  { path: "/market-scanner", shell: "public", title: "Market scanner", view: () => ScannerPage() },
  { path: "/pricing", shell: "public", title: "Pricing", view: () => PricingPage() },
  { path: "/brokers", shell: "public", title: "Broker directory", view: () => BrokersPage() },
  { path: "/about", shell: "public", title: "About", view: () => AboutPage() },
  { path: "/contact", shell: "public", title: "Contact", view: () => ContactPage() },
  { path: "/faq", shell: "public", title: "FAQ", view: () => FaqPage() },
  { path: "/terms", shell: "public", title: "Terms & conditions", view: () => TermsPage() },
  { path: "/privacy", shell: "public", title: "Privacy policy", view: () => PrivacyPage() },
  { path: "/risk-disclosure", shell: "public", title: "Risk disclosure", view: () => RiskDisclosurePage() },

  /* ---------------- auth ---------------- */
  { path: "/login", shell: "auth", title: "Sign in", view: () => LoginPage() },
  { path: "/register", shell: "auth", title: "Registration", view: () => RegisterPage() },
  { path: "/forgot-password", shell: "auth", title: "Password recovery", view: () => ForgotPasswordPage() },
  { path: "/reset-password", shell: "auth", title: "Reset password", view: () => ResetPasswordPage() },

  /* ---------------- workspace ---------------- */
  { path: "/app", shell: "app", title: "Overview", view: () => OverviewPage() },
  { path: "/app/signals", shell: "app", title: "Live signals", view: () => SignalsPage() },
  { path: "/app/signals/:symbol", shell: "app", title: "Signal detail", view: (params) => SignalDetailPage(params) },
  { path: "/app/charts", shell: "app", title: "Advanced charts", view: () => ChartsPage() },
  { path: "/app/indicators", shell: "app", title: "Indicator library", view: () => IndicatorLibraryPage() },
  { path: "/app/scanner", shell: "app", title: "Market scanner", view: () => AppScannerPage() },
  { path: "/app/strategies", shell: "app", title: "Strategy explorer", view: () => StrategyExplorerPage() },
  { path: "/app/backtesting", shell: "app", title: "Backtesting", view: () => BacktestingPage() },
  { path: "/app/diagnostics", shell: "app", title: "Diagnostics", view: () => DiagnosticsPage() },
  { path: "/app/positions", shell: "app", title: "Open positions", view: () => PositionsPage() },
  { path: "/app/history", shell: "app", title: "Trade history", view: () => HistoryPage() },
  { path: "/app/portfolio", shell: "app", title: "Portfolio", view: () => PortfolioPage() },
  { path: "/app/watchlist", shell: "app", title: "Watchlist", view: () => WatchlistPage() },
  { path: "/app/analytics", shell: "app", title: "Performance analytics", view: () => AnalyticsPage() },
  { path: "/app/profile", shell: "app", title: "Profile", view: () => ProfilePage() },
  { path: "/app/settings", shell: "app", title: "Account settings", view: () => SettingsPage() },

  /* ---------------- platform modules ---------------- */
  { path: "/app/broker-linking", shell: "app", title: "Broker linking", view: () => BrokerLinkingPage() },
  { path: "/app/cashback", shell: "app", title: "Cashback", view: () => CashbackPage() },
  { path: "/app/wallet", shell: "app", title: "Wallet", view: () => WalletPage() },
  { path: "/app/withdrawals", shell: "app", title: "Withdrawals", view: () => WithdrawalsPage() },
  { path: "/app/partner", shell: "app", title: "Partner dashboard", view: () => PartnerPage() },
  { path: "/app/referrals", shell: "app", title: "Referrals", view: () => ReferralsPage() },
  { path: "/app/notifications", shell: "app", title: "Notifications", view: () => NotificationsPage() },

  /* ---------------- administration ---------------- */
  { path: "/app/admin", shell: "app", title: "Admin overview", view: () => AdminPage() },
  { path: "/app/admin/users", shell: "app", title: "User management", view: () => AdminUsersPage() },
  { path: "/app/admin/brokers", shell: "app", title: "Broker management", view: () => AdminBrokersPage() },
  { path: "/app/admin/audit", shell: "app", title: "Audit & reconciliation", view: () => AdminAuditPage() },
];
