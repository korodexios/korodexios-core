// The shapes of the UI contract (GET /api/v1/ui/manifest, /api/v1/ui/prefs, /api/v1/ui/catalog).
// 'kdx ui types' writes the route list of the live daemon to schema.ts beside this file.

export type PanelType =
  | "table"
  | "keyvalue"
  | "log"
  | "text"
  | "form"
  | "actions"
  | "settings"
  | "embed";
export type CellKind = "text" | "chip" | "bytes" | "duration" | "time" | "link" | "code" | "media";
export type Tone = "ok" | "warn" | "bad" | "busy" | "muted";
export type Scalar = string | number | boolean;

export interface ButtonSpec {
  id: string;
  label: string;
  command: string;
  args: Record<string, Scalar>;
  confirm: boolean;
  danger: boolean;
}

export interface ColumnSpec {
  key: string;
  label: string;
  kind?: CellKind;
  tones?: Record<string, Tone>;
}

export interface PanelSpec {
  id: string;
  type: PanelType;
  title: string;
  help: string;
  refresh: number;
  /** Bus event name prefixes that make the panel load again ("queue.", "player.track"). */
  refresh_on?: string[];
  dock?: "bottom";
  locked?: boolean;
  source?: string;
  path?: string;
  columns?: ColumnSpec[];
  actions?: ButtonSpec[];
  text?: string;
  command?: string;
  args?: Record<string, Scalar>;
  buttons?: ButtonSpec[];
  /** embed: a path of a static mount on this daemon, and the frame height in pixels. */
  src?: string;
  height?: number;
  /** settings: the module or config group the panel edits. */
  module?: string;
  group?: string;
  /** The same screen from a terminal ("kdx queue list"), shown under the panel. */
  terminal?: string;
  /** Panels with one heading are listed together in the side list. */
  heading?: string;
}

/** A Home card ([[ui.cards]]): one value from a route; a click opens the panel 'opens'. */
export interface CardSpec {
  id: string;
  label: string;
  source: string;
  path: string;
  kind?: "number" | "bytes" | "duration" | "time";
  tones?: Record<string, Tone>;
  opens?: string;
}

export interface ModuleSpec {
  module: string;
  title: string;
  icon: string;
  order: number;
  panels: PanelSpec[];
  /** One line: what the area is for (Home, Help). */
  help?: string;
  position?: "top" | "bottom";
  cards?: CardSpec[];
}

export interface Manifest {
  version: number;
  locale: string;
  modules: ModuleSpec[];
  issues: { module: string; panel?: string; message: string }[];
}

export interface Overlay {
  label?: string;
  hidden?: boolean;
  order?: number;
}

export interface Prefs {
  nav: Record<string, Overlay>;
  panels: Record<string, Overlay>;
  values: Record<string, Record<string, Scalar>>;
  defaults: Record<string, Record<string, Scalar>>;
  settings: {
    last_tab?: string;
    locale?: string;
    theme?: string;
    accent?: string;
    density?: string;
    font_size?: string;
    start_area?: string;
  };
  /** The window shape the built-in shell keeps; the app reads ribbon, favorites and area. */
  layout: { ribbon?: "icons" | "labels"; favorites?: string[]; area?: string; [key: string]: unknown };
}

export interface CliArgSpec {
  dest: string;
  flags: string[];
  positional: boolean;
  kind: string;
  action: string | null;
  nargs: string | number | null;
  choices: string[];
  default: unknown;
  required: boolean;
  help: string;
}

export interface CommandSpec {
  path: string;
  help: string;
  module: string;
  remote: boolean;
  danger: boolean;
  role: string;
  args: CliArgSpec[];
}

export interface Status {
  app: { name?: string; state: string; version?: string; uptime_seconds?: number };
  modules: {
    total: number;
    by_state?: Record<string, number>;
    modules?: { name: string; description?: string; state?: string }[];
  };
}

export interface Me {
  name: string;
  role: string;
}

export const emptyPrefs = (): Prefs => ({
  nav: {},
  panels: {},
  values: {},
  defaults: {},
  settings: {},
  layout: {},
});

/** The status words of the console, most severe first; a state is shown with an icon or text too. */
export type State = "error" | "waiting" | "warning" | "running" | "ok" | "done";
export const STATE_ORDER: State[] = ["error", "waiting", "warning", "running", "ok", "done"];
export type Counts = Partial<Record<State, number>>;

/** GET /api/v1/ui/sign-in: what the sign-in page may offer. It holds no secret and no user name. */
export interface SignInInfo {
  methods: string[];
  setup_needed: boolean;
  setup_needs_code: boolean;
  secure: boolean;
  local: boolean;
  public_url: string;
  strict_refuses_http: boolean;
}
