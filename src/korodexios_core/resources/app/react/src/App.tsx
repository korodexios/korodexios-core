import { Fragment, useEffect, useState } from "react";
import type { FormEvent, KeyboardEvent } from "react";

import {
  ApiError,
  applyLook,
  declaredAreas,
  headed,
  loadTheme,
  manifest as loadManifest,
  readRoute,
  signIn,
  startArea,
  status as loadStatus,
  upTime,
  visibleAreas,
  whoami,
  writeRoute,
} from "./kdx";
import type { Area, Manifest, Me, Status } from "./kdx";
import { Panel } from "./panels";
import { AppProvider, useApp, useT } from "./state";

// Shown when the daemon refuses us: the token is typed here, never put into code or a URL.
function SignIn({ onDone }: { onDone: () => void }) {
  const t = useT();
  const [token, setToken] = useState("");
  const submit = async (event: FormEvent) => {
    event.preventDefault();
    await signIn(token);
    setToken("");
    onDone();
  };
  return (
    <form className="card signin" onSubmit={(event) => void submit(event)}>
      <h2>{t("Sign in")}</h2>
      <p className="muted">{t("Paste the token from 'kdx ui --no-browser' or var/chassis.ipc.")}</p>
      <input
        type="password"
        aria-label="token"
        autoComplete="off"
        value={token}
        onChange={(event) => setToken(event.target.value)}
      />
      <button type="submit" className="primary">
        {t("Sign in")}
      </button>
    </form>
  );
}

// The same frame as the built-in shell: areas on the left (Home, one per module, Settings),
// the area's screens beside them, the chosen screen in the middle, a status bar below. The
// person's names, order, hiding, start area and look come from /api/v1/ui/prefs, so what they
// set in 'kdx ui' or 'kdx ui menu|look' shows here too.
const STATUS_MS = 15000;
const narrow = () => window.matchMedia?.("(max-width: 699px)").matches ?? false;

function Shell({ onSignedIn }: { onSignedIn: () => void }) {
  const t = useT();
  const { prefs, save, ready } = useApp();
  const [status, setStatus] = useState<Status | null>(null);
  const [me, setMe] = useState<Me | null>(null);
  const [manifest, setManifest] = useState<Manifest | null>(null);
  const [error, setError] = useState("");
  const [locked, setLocked] = useState(false);
  const [offline, setOffline] = useState(false);
  const [where, setWhere] = useState({ area: "", panel: "" });
  const [sideOpen, setSideOpen] = useState(false);
  const locale = prefs.settings.locale ?? "";

  const fail = (reason: Error) => {
    if (reason instanceof ApiError && reason.status === 401) setLocked(true);
    else setError(reason.message);
  };

  useEffect(() => {
    const refresh = () =>
      loadStatus()
        .then((value) => {
          setStatus(value);
          setOffline(false);
        })
        .catch((reason) => {
          if (reason instanceof ApiError && reason.status === 401) setLocked(true);
          else setOffline(true);
        });
    refresh();
    whoami().then(setMe).catch(() => undefined);
    const timer = window.setInterval(refresh, STATUS_MS);
    return () => window.clearInterval(timer);
  }, []);

  useEffect(() => {
    loadManifest(locale).then(setManifest).catch(fail);
  }, [locale]);

  useEffect(() => {
    applyLook(prefs.settings);
    loadTheme().then(() => applyLook(prefs.settings)).catch(() => undefined);
  }, [prefs.settings]);

  const areas: Area[] = visibleAreas(declaredAreas(manifest?.modules ?? [], t), prefs);
  const area = areas.find((item) => item.id === where.area) ?? areas[0];
  const panel = area?.panels.find((item) => item.id === where.panel) ?? area?.panels[0];

  const go = (areaId: string, panelId = "") => {
    const target = areas.find((item) => item.id === areaId) ?? areas[0];
    if (!target) return;
    const changed = target.id !== where.area;
    setWhere({ area: target.id, panel: panelId });
    writeRoute(target.id, (target.panels.find((item) => item.id === panelId) ?? target.panels[0])?.id ?? "");
    // on a phone the list opens only when there is a choice to make
    setSideOpen(changed && narrow() && target.panels.length > 1);
    if (changed) void save({ layout: { area: target.id } }).catch(() => undefined);
  };

  // open where the person wants once both the manifest and their choices are in
  useEffect(() => {
    if (!manifest || !ready || where.area) return;
    const start = startArea(areas, prefs, window.location.hash);
    go(start.area, start.panel);
  }, [manifest, ready]); // once: later moves come from clicks and the address

  useEffect(() => {
    const onHash = () => {
      const route = readRoute(window.location.hash);
      if (route) go(route.area, route.panel);
    };
    window.addEventListener("hashchange", onHash);
    return () => window.removeEventListener("hashchange", onHash);
  });

  if (locked) return <SignIn onDone={onSignedIn} />;

  // up and down walk the areas strip
  const ribbonKeys = (event: KeyboardEvent<HTMLElement>) => {
    const items = [...event.currentTarget.querySelectorAll<HTMLElement>(".ribbon-item")];
    const step = ({ ArrowDown: 1, ArrowUp: -1 } as Record<string, number>)[event.key];
    const index = items.indexOf(document.activeElement as HTMLElement);
    if (!step || index < 0) return;
    event.preventDefault();
    items[(index + step + items.length) % items.length].focus();
  };
  const initial = (title: string) => title.trim().charAt(0).toUpperCase() || "?";

  return (
    <div className="shell">
      <header className="topbar">
        <button type="button" className="narrow-only" aria-label={t("Show the side list")} onClick={() => setSideOpen(!sideOpen)}>≡</button>
        <button type="button" className="brand" title={t("Go to Home")} onClick={() => go(areas[0]?.id ?? "home")}>@TITLE@</button>
        <span className="crumbs">{area?.title}{panel && area && area.panels.length > 1 ? ` / ${panel.title}` : ""}</span>
        <span className="grow" />
        {status || offline ? (
          <span className={`pill${offline ? " bad" : ""}`} data-testid="state">
            {offline ? t("offline") : t(status?.app.state ?? "")}
          </span>
        ) : null}
      </header>
      {offline ? (
        <p className="error" role="alert">
          {t("The daemon does not answer. The page tries again every 15 seconds; in a terminal, kdx status tells whether it runs.")}
        </p>
      ) : null}
      {error ? <p className="error">{error}</p> : null}
      <div className="body">
        <nav className={`ribbon${prefs.layout.ribbon !== "icons" ? " labels" : ""}`} aria-label={t("Areas")} onKeyDown={ribbonKeys}>
          {areas.map((item, index) => (
            <Fragment key={item.id}>
              {item.position === "bottom" && areas[index - 1]?.position !== "bottom" ? <span className="spacer" /> : null}
              <button type="button" className="ribbon-item" data-area={item.id} title={item.title}
                aria-current={item.id === area?.id ? "page" : undefined} onClick={() => go(item.id)}>
                <span className="icon" aria-hidden="true">{initial(item.title)}</span>
                <span className="label">{item.title}</span>
              </button>
            </Fragment>
          ))}
        </nav>
        {area ? (
          <aside className={`side${sideOpen ? "" : " closed"}`} aria-label={t("Side list")}>
            <h2>{area.title}</h2>
            {headed(area.panels).map((group) => (
              <Fragment key={group.heading}>
                {group.heading ? <h3 className="side-heading">{group.heading}</h3> : null}
                {group.panels.map((item) => (
                  <button key={item.id} type="button" className="side-item" data-panel={item.id}
                    title={item.help || undefined} aria-current={item.id === panel?.id ? "page" : undefined}
                    onClick={() => {
                      go(area.id, item.id);
                      setSideOpen(false);
                    }}>
                    {item.title}
                  </button>
                ))}
              </Fragment>
            ))}
            {area.panels.length ? null : <p className="muted">{t("This area declares nothing to list.")}</p>}
          </aside>
        ) : null}
        <main onClick={() => setSideOpen(false)}>
          {area && panel ? (
            <>
              <h1>{panel.title}</h1>
              <Panel key={`${area.id}.${panel.id}`} module={area.id} panel={panel} solo frame={{ status, areas, go }} />
            </>
          ) : manifest ? (
            <p className="muted">{t("No module declares a [ui] table yet. Add one to a kdx_module.toml.")}</p>
          ) : null}
          {manifest?.issues.map((issue) => (
            <p key={`${issue.module}.${issue.panel ?? ""}.${issue.message}`} className="error">
              {issue.module}
              {issue.panel ? `.${issue.panel}` : ""}: {issue.message}
            </p>
          ))}
        </main>
      </div>
      <footer className="statusbar">
        <span>{offline ? t("Daemon offline") : status ? `${t("Daemon")} ${t(status.app.state)}` : ""}</span>
        {status?.app.uptime_seconds !== undefined ? <span>{t("up")} {upTime(status.app.uptime_seconds)}</span> : null}
        {status?.app.version ? <span>v{status.app.version}</span> : null}
        <span className="grow" />
        <span>{me ? `${me.name} · ${me.role}` : ""}</span>
      </footer>
    </div>
  );
}

export function App() {
  // a new key after signing in mounts everything again, so every panel loads with the session
  const [session, setSession] = useState(0);
  return (
    <AppProvider key={session}>
      <Shell onSignedIn={() => setSession((n) => n + 1)} />
    </AppProvider>
  );
}
