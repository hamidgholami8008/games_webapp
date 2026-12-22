import {
  createContext,
  useContext,
  useEffect,
  useRef,
  useState,
  type ReactNode,
  type FormEvent,
} from "react";
import { Navigate, useLocation } from "react-router-dom";
import {
  ArrowRight,
  Eye,
  EyeOff,
  KeyRound,
  LoaderCircle,
  LockKeyhole,
  LogOut,
  UserRound,
} from "lucide-react";
import { Button } from "@/components/ui/button";
import { api, apiOrigin, ApiError, Dashboard } from "./lib/api";
import { Heading } from "./cards";
import { Landscape } from "./landscape";

type Session = { username: string };
const Account = createContext<{
  username: string;
  updateSession: (session: Session | null) => void;
}>({ username: "", updateSession: () => {} });

// The server may supply a return path for a protected deep link. Only accept app routes.
function destination(search: string) {
  const next = new URLSearchParams(search).get("next") || "/";
  return /^\/(?:library|settings|watchlist|game\/\d+)?(?:[?#].*)?$/.test(next)
    ? next
    : "/";
}

export function SessionGate({ children }: { children: ReactNode }) {
  const [session, setSession] = useState<Session | null>();
  const [failed, setFailed] = useState(false);
  const [loggedOut, setLoggedOut] = useState(false);
  const channel = useRef<BroadcastChannel | null>(null);
  const { pathname, search, hash } = useLocation();
  const onLogin = pathname === "/login";

  useEffect(() => {
    document.title = onLogin ? "Sign in · GameDeck" : "GameDeck";
  }, [onLogin]);

  useEffect(() => {
    let request: AbortController;
    function check() {
      request?.abort();
      request = new AbortController();
      const { signal } = request;
      setSession(undefined);
      setFailed(false);
      api<Session>("auth/session", "GET", undefined, signal)
        .then((user) => {
          if (!signal.aborted) {
            setLoggedOut(false);
            setSession(user);
          }
        })
        .catch((e) => {
          if (signal.aborted) return;
          if (e instanceof ApiError && e.status === 401) setSession(null);
          else setFailed(true);
        });
    }
    function expired() {
      setSession(null);
    }
    function restored(e: PageTransitionEvent) {
      if (e.persisted) check();
    }
    window.addEventListener("gamedeck:expired", expired);
    window.addEventListener("pageshow", restored);
    if ("BroadcastChannel" in window) {
      channel.current = new BroadcastChannel("gamedeck:auth");
      channel.current.onmessage = check;
    }
    check();
    return () => {
      request.abort();
      window.removeEventListener("gamedeck:expired", expired);
      window.removeEventListener("pageshow", restored);
      channel.current?.close();
    };
  }, []);

  function updateSession(next: Session | null) {
    setLoggedOut(next === null);
    setSession(next);
    // Other tabs check the shared cookie. No identity or credential crosses this channel.
    channel.current?.postMessage("changed");
  }
  if (failed)
    return (
      <main className="session-state" role="alert">
        <p>Couldn’t reach the GameDeck server to check your session.</p>
        {apiOrigin && (
          <p>
            Check that your connection can reach {new URL(apiOrigin).hostname}.
          </p>
        )}
        <Button onClick={() => window.location.reload()}>Try again</Button>
      </main>
    );
  if (session === undefined)
    return (
      <main className="session-state" role="status">
        <LoaderCircle className="animate-spin text-primary" />
        <span className="sr-only">Checking session…</span>
      </main>
    );
  if (!session)
    return onLogin ? (
      <Login onSuccess={updateSession} />
    ) : (
      <Navigate
        replace
        to={
          loggedOut
            ? "/login"
            : "/login?next=" + encodeURIComponent(pathname + search + hash)
        }
      />
    );
  if (onLogin) return <Navigate replace to={destination(search)} />;
  return (
    <Account.Provider value={{ username: session.username, updateSession }}>
      {children}
    </Account.Provider>
  );
}

function Username({ initial }: { initial?: string }) {
  return (
    <div className="auth-field">
      <label htmlFor="username">Username</label>
      <div>
        <UserRound />
        <input
          id="username"
          name="username"
          autoComplete="username"
          defaultValue={initial}
          required
          maxLength={64}
          autoCapitalize="none"
          spellCheck={false}
        />
      </div>
    </div>
  );
}

function Password({ name, label }: { name: string; label: string }) {
  const [visible, toggle] = useState(false);
  const creating = name === "new_password" || name === "confirmation";
  return (
    <div className="auth-field">
      <label htmlFor={name}>{label}</label>
      <div>
        <LockKeyhole />
        <input
          id={name}
          name={name}
          autoComplete={creating ? "new-password" : "current-password"}
          type={visible ? "text" : "password"}
          required
          minLength={creating ? 12 : undefined}
          maxLength={256}
        />
        <button
          type="button"
          className="icon-btn"
          onClick={() => toggle(!visible)}
          aria-label={(visible ? "Hide " : "Show ") + label.toLowerCase()}
        >
          {visible ? <EyeOff /> : <Eye />}
        </button>
      </div>
    </div>
  );
}

function authMessage(e: unknown) {
  return e instanceof ApiError
    ? e.message
    : "Couldn’t reach GameDeck. Try again.";
}

function Login({ onSuccess }: { onSuccess: (session: Session) => void }) {
  const [busy, setBusy] = useState(false);
  const [error, warn] = useState("");
  const [blocked, setBlocked] = useState(false);
  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const data = new FormData(event.currentTarget);
    setBusy(true);
    warn("");
    try {
      const account = await api<Session>("auth/login", "POST", {
        username: String(data.get("username")).trim(),
        password: data.get("password"),
      });
      if (apiOrigin) {
        // A browser can accept the login response but reject cross-site cookies.
        try {
          await api<Session>("auth/session");
        } catch (e) {
          if (!(e instanceof ApiError && e.status === 401)) throw e;
          setBlocked(true);
          setBusy(false);
          return;
        }
      }
      onSuccess(account);
    } catch (e) {
      warn(authMessage(e));
      setBusy(false);
    }
  }
  return (
    <main className="sign-in">
      <div className="sign-art">
        <Landscape />
        <div className="brand">
          <img src={import.meta.env.BASE_URL + "icon.svg"} width="36" alt="" />
          GameDeck
        </div>
      </div>
      <div className="sign-body">
        <form method="post" className="auth-form" onSubmit={submit}>
          <div className="sign-intro">
            <h1>Welcome back</h1>
            <p>Sign in to your GameDeck dashboard.</p>
          </div>
          {blocked ? (
            <div role="alert">
              <p>
                Your browser blocked the login cookie. Sign in directly on the
                GameDeck server.
              </p>
              <a className="text-link" href={apiOrigin} rel="noreferrer">
                Open GameDeck <ArrowRight size={16} />
              </a>
            </div>
          ) : (
            <>
              <Username />
              <Password name="password" label="Password" />
              {error && <p role="alert">{error}</p>}
              <Button type="submit" className="action" disabled={busy}>
                {busy ? (
                  <>
                    <LoaderCircle className="animate-spin" />
                    Signing in…
                  </>
                ) : (
                  <>
                    Sign in <ArrowRight />
                  </>
                )}
              </Button>
            </>
          )}
        </form>
      </div>
    </main>
  );
}

export function Logout({ compact = false }: { compact?: boolean }) {
  const { updateSession } = useContext(Account);
  const { notify } = useContext(Dashboard);
  const [busy, setBusy] = useState(false);
  async function logout() {
    setBusy(true);
    try {
      await api("auth/logout", "POST");
      updateSession(null);
    } catch (e) {
      notify(authMessage(e));
      setBusy(false);
    }
  }
  return (
    <button
      type="button"
      className={compact ? "icon-btn" : "text-link"}
      disabled={busy}
      title="Log out"
      aria-label="Log out"
      onClick={logout}
    >
      <LogOut size={18} />
      {!compact && "Log out"}
    </button>
  );
}

export function AccountSettings() {
  const { username, updateSession } = useContext(Account);
  const { notify } = useContext(Dashboard);
  const [busy, setBusy] = useState(false);
  const [error, warn] = useState("");
  const [changingPassword, setChangingPassword] = useState(false);
  async function save(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy) return;
    const form = event.currentTarget;
    const data = new FormData(form);
    const newUsername = String(data.get("username")).trim();
    const password = changingPassword ? data.get("new_password") : undefined;
    if (!newUsername) return warn("Enter a username.");
    if (/\p{Cc}/u.test(newUsername))
      return warn("Remove control characters from the username.");
    if (changingPassword && password !== data.get("confirmation"))
      return warn("The new passwords don’t match.");
    if (!password && newUsername === username)
      return warn("Change your username or choose a new password first.");
    setBusy(true);
    warn("");
    try {
      const account = await api<Session>("auth/account", "PUT", {
        username: newUsername,
        current_password: data.get("current_password"),
        new_password: password,
      });
      form.reset();
      updateSession(account);
      setChangingPassword(false);
      notify("Account updated.");
    } catch (e) {
      warn(authMessage(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <section>
      <Heading icon={<KeyRound />} right={<Logout />}>
        Account
      </Heading>
      <form
        className="auth-form panel account-form"
        method="post"
        onSubmit={save}
        key={username}
      >
        <Username initial={username} />
        <Password name="current_password" label="Current password" />
        <label className="change-password">
          <input
            type="checkbox"
            checked={changingPassword}
            onChange={(e) => {
              setChangingPassword(e.target.checked);
              warn("");
            }}
          />
          Change password
        </label>
        {changingPassword && (
          <>
            <Password name="new_password" label="New password" />
            <Password name="confirmation" label="Confirm new password" />
            <p>Use at least 12 characters.</p>
          </>
        )}
        <p>Saving changes signs you out on other devices.</p>
        {error && <p role="alert">{error}</p>}
        <Button type="submit" className="action" disabled={busy}>
          {busy ? "Saving…" : "Save changes"}
        </Button>
      </form>
    </section>
  );
}
