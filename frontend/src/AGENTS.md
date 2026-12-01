# frontend/src/ AGENTS.md

## OVERVIEW
React 19 SPA — TypeScript, Vite 7, Tailwind CSS v4, React Router v7, axios. Dashboard for Debian-based server management with cookie-based auth.

## STRUCTURE
```
frontend/src/
├── main.tsx             # React entry point, renders <App />
├── App.tsx              # All routes: /login + 22 protected pages under <ProtectedRoute><Layout />
├── index.css            # Global styles (Tailwind imports)
├── components/          # Layout, ProtectedRoute, ui.tsx, ResizableModal, MfaCard, FileViewerModal
│   ├── Layout.tsx       # Sidebar/nav shell for protected pages
│   ├── ProtectedRoute.tsx  # Auth guard (redirects to /login)
│   ├── ui.tsx           # PageHeader, Alert, Spinner, ConfirmModal/confirmDialog, EmptyState, getErrorDetail
│   ├── ResizableModal.tsx  # Drag/resize dialog (header drag, edge+corner handles,
│                            #   maximize/restore, Escape, arrow-key resize)
│   └── MfaCard.tsx      # Self-service TOTP enrollment on /settings: QR, secret, confirm,
│                         #   one-shot recovery codes, disable (password + code re-entry)
├── contexts/
│   └── AuthContext.tsx  # user state; login(username), logout() → POST /auth/logout then /login
├── lib/
│   └── api.ts           # Axios instance + ALL API call helpers (~100 exported functions)
├── types/
│   └── api.ts           # All TypeScript type definitions for API payloads
├── pages/               # 23 route page components (<Domain>Page.tsx)
│   ├── LoginPage        ├── HomePage (/)       ├── DashboardPage
│   ├── ServicesPage     ├── ProcessesPage     ├── AptPage
│   ├── CronPage         ├── TimersPage        ├── LogsPage
│   ├── StoragePage      ├── UsersPage         ├── SSHKeysPage
│   ├── FileManagerPage  ├── TerminalPage      ├── DockerPage
│   ├── WireGuardPage    ├── FirewallPage      ├── SecurityPage
│   ├── AppsPage         ├── AppStorePage      ├── CustomScriptsPage
│   └── DebInstallerPage └── SettingsPage
└── hooks/               # useAuth.ts — auth hook (add future custom hooks here)
```

## WHERE TO LOOK
| Task | Location | Notes |
|------|----------|-------|
| Add new page | `pages/<Name>Page.tsx` | Add route in `App.tsx` AND nav entry in `components/Layout.tsx` |
| Add shared component | `components/` | Layout, ProtectedRoute, ui.tsx kit, ResizableModal exist today |
| Modify auth flow | `contexts/AuthContext.tsx` + `lib/api.ts` | Cookies handled in api.ts interceptors |
| Add API call | `lib/api.ts` | Export a typed helper; add types to `types/api.ts` |
| Add TypeScript types | `types/api.ts` | Single file for all API types |

## CONVENTIONS
- **Auth is cookie-based, NOT Bearer**: axios instance uses `baseURL: '/api'`, `withCredentials: true`; no Authorization headers anywhere
- **Login can be two-step**: `login()` returns `LoginResponse`, and `status: 'mfa_required'` means *no cookies were set* — `LoginPage` switches to a code step and calls `verifyMfaLogin(mfa_token, code)`. Only `status: 'ok'` may seed `accessTokenExpiresAt`; the challenge response's `expires_in` is the pending-token TTL, not an access-token lifetime. The `mfa_token` lives in component state only, never localStorage.
- `/auth/mfa/verify` is in `shouldAttemptRefresh()`'s exclusion list alongside login/refresh — it runs before a session exists, so a 401 there must not trigger a refresh
- `api.ts` request interceptor injects `X-CSRF-Token` from the `csrf_token` cookie on non-GET requests and calls `ensureFreshToken()` first (proactive refresh when the access token is <2 min from expiry, plus once per page load)
- Response interceptor: on 401 → single refresh attempt via `POST /auth/refresh` → retry original request once → redirect `/login` if it fails
- Route structure: `/login`, then protected: `/` (HomePage), `/dashboard`, `/services`, `/processes`, `/apt`, `/cron`, `/timers`, `/logs`, `/storage`, `/users`, `/ssh-keys`, `/files`, `/terminal`, `/docker`, `/wireguard`, `/firewall`, `/security`, `/apps`, `/store`, `/scripts`, `/deb-installer`, `/settings`
- Catch-all redirect: `*` → `/` (Navigate replace) — NOT /dashboard
- Page naming: `<Domain>Page.tsx` (e.g., `ServicesPage.tsx`)
- Styling: Tailwind CSS v4 utility classes only — no CSS modules, no CSS-in-JS
- Icons: `lucide-react`; charts: `recharts`; terminal: `@xterm/xterm` (+ fit/webgl addons)
- Dialogs with lots of content (the file editor) use `ResizableModal`, not a fixed `max-w-*` box: the geometry is clamped to the viewport on drag, window resize and maximize toggle
- State: React context (`AuthContext`) only — no Redux/Zustand
- TypeScript: `noUnusedLocals`, `noUnusedParameters`, `noFallthroughCasesInSwitch`, `erasableSyntaxOnly`, `verbatimModuleSyntax` — note `"strict"` is NOT enabled in tsconfig
- Build: `npm run build` = `tsc -b && vite build` → outputs to `../backend/app/static/`
- Vitest + Testing Library with `vitest.config.ts`/`setupTests.ts`; `npm run test` (`vitest run`); tests: `lib/api.test.ts` (auth refresh), `components/ui.test.tsx` (shared kit), `components/FileViewerModal.test.tsx`

## ANTI-PATTERNS
- Never use Bearer tokens or store tokens in localStorage/sessionStorage — auth lives in httpOnly cookies set by the backend
- Never bypass the axios instance for API calls — interceptors handle CSRF + token refresh (raw `fetch` is used ONLY inside `doRefresh()` itself)
- Never add routes without updating both `App.tsx` and the nav in `Layout.tsx`
- Never edit files under `backend/app/static/` — they are build output
- Put new custom hooks in `hooks/`; `useAuth.ts` is the only one today
