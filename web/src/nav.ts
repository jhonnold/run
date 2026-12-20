export interface NavEntry {
  path: string;
  label: string;
  /** The label in the side navigation, if it differs. */
  deskLabel?: string;
  /** The `d` attribute of a 24 × 24 stroke icon. */
  icon: string;
  /** The entry is one of the phone tabs. */
  tab: boolean;
}

export const NAV_ENTRIES: readonly NavEntry[] = [
  {
    path: "/",
    label: "Today",
    deskLabel: "Overview",
    icon: "M3 11l9-7 9 7v9a1 1 0 0 1-1 1h-5v-6h-6v6H4a1 1 0 0 1-1-1z",
    tab: true,
  },
  {
    path: "/activities",
    label: "Activities",
    icon: "M3 12h4l3-8 4 16 3-8h4",
    tab: true,
  },
  {
    path: "/plan",
    label: "Plan",
    icon: "M3 7a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2zM3 10h18M8 3v4M16 3v4",
    tab: true,
  },
  {
    path: "/health",
    label: "Health",
    icon: "M20.8 5.6a5 5 0 0 0-7.6.6L12 7.6l-1.2-1.4a5 5 0 0 0-7.6 6.4L12 21l8.8-8.4a5 5 0 0 0 0-7z",
    tab: true,
  },
  {
    path: "/disruptions",
    label: "Disruptions",
    icon: "M12 3l9 16H3zM12 10v4M12 17h.01",
    tab: false,
  },
  {
    path: "/adjustments",
    label: "Adjustments",
    icon: "M4 6h16M4 12h16M4 18h16M9 4v4M15 10v4M7 16v4",
    tab: false,
  },
  {
    path: "/records",
    label: "Records",
    icon: "M8 21h8M12 17v4M7 4h10v5a5 5 0 0 1-10 0zM7 6H4a3 3 0 0 0 3 4M17 6h3a3 3 0 0 1-3 4",
    tab: false,
  },
  {
    path: "/settings",
    label: "Settings",
    icon: "M12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6zM12 2v3M12 19v3M2 12h3M19 12h3M4.9 4.9l2.1 2.1M17 17l2.1 2.1M4.9 19.1L7 17M17 7l2.1-2.1",
    tab: false,
  },
];
