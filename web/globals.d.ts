// What the page modules read from outside themselves: the deployment settings (/config.js, hub/settings.py),
// the shell (hub.js) and the vendor graph libraries that
// knowledge.html loads as classic scripts. Everything else is imported.

interface BeaconConfig {
  owner: { id: string; name: string; names: string[] };
  hub: { machine: string; https: string; agent_home: string };
  machines: string[];
  machine_icons: Record<string, string>;
  project_names: Record<string, string>;
  /** project -> a palette name from tokens.css (cyan, violet, …) */
  project_colors?: Record<string, string>;
  site_names: Record<string, string>;
  timezone: string;
  game: string;
}

interface Window {
  BEACON: BeaconConfig;
  /** Re-reads the Decisions badge after an answer (hub.js). */
  hubRefreshBadge?: () => void;
  /** The feedback pen (feedback.js); copy() is the page copy its picture is drawn from, for the layout check. */
  hubFeedback?: { copy: () => Promise<SVGElement> };
  hubUx?: { log: (k: string, fields?: Record<string, unknown>) => void; page: () => string };
  /** Safari's prefix (older iPhones). */
  webkitAudioContext?: typeof AudioContext;
  modernScreenshot?: { domToPng: (node: Node, options?: object) => Promise<string> };
}

interface Navigator {
  /** iOS Safari: true when opened from the home screen. */
  standalone?: boolean;
  /** Safari 16.4+: how audio mixes with other apps (Labs' voice). */
  audioSession?: { type: string };
}

/** force-graph (vendor/force-graph.min.js) and d3-force (vendor/d3-*.min.js), classic scripts on Knowledge. */
declare const ForceGraph: any;
declare const d3: any;
