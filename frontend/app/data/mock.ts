export type Speaker = "you" | "socrates";

export type TranscriptMessage = {
  id: string;
  speaker: Speaker;
  text: string;
  timestamp: string;
};

export type Severity = "critical" | "high" | "medium" | "low";

export type Alert = {
  id: string;
  severity: Severity;
  username: string;
  eventType: string;
  sourceIp: string;
  country: string;
  timestamp: string;
  confidence: number;
};

export type ActionStatus = "done" | "pending" | "failed";

export type ActionLogEntry = {
  id: string;
  icon: "lock" | "freeze" | "slack" | "mail" | "doc";
  description: string;
  detail?: string;
  link?: { label: string; href: string };
  timestamp: string;
  status: ActionStatus;
};

export type SuggestedAction = {
  id: string;
  /** Alert this recommendation responds to; rendered under that card. */
  alertId: string;
  icon: "lock" | "freeze" | "slack" | "mail" | "doc";
  title: string;
  description: string;
};

export const transcript: TranscriptMessage[] = [
  {
    id: "m1",
    speaker: "socrates",
    text:
      "New high-confidence wire transfer alert on noah.patel — $48,200 outbound to a previously unseen beneficiary in Lagos. Source IP geolocates to Nigeria. Want me to investigate?",
    timestamp: "09:43:51",
  },
  {
    id: "m2",
    speaker: "you",
    text: "Yeah. Lock the account.",
    timestamp: "09:43:55",
  },
  {
    id: "m3",
    speaker: "socrates",
    text:
      "Account noah.patel locked. Pending wire transfer frozen. Active sessions revoked across Okta and the banking portal.",
    timestamp: "09:44:02",
  },
  {
    id: "m4",
    speaker: "you",
    text: "Ping the SOC channel.",
    timestamp: "09:44:14",
  },
  {
    id: "m5",
    speaker: "socrates",
    text:
      "Slack message posted to #soc-incidents with a link to this session and the alert detail.",
    timestamp: "09:44:18",
  },
  {
    id: "m6",
    speaker: "you",
    text: "Email the CISO. Cc security-leads.",
    timestamp: "09:44:30",
  },
  {
    id: "m7",
    speaker: "socrates",
    text:
      "Email sent to ciso@company.com with security-leads@company.com on cc. Subject: Wire transfer block — noah.patel.",
    timestamp: "09:44:34",
  },
  {
    id: "m8",
    speaker: "you",
    text: "Spin up an IR doc and share it with the team.",
    timestamp: "09:44:46",
  },
  {
    id: "m9",
    speaker: "socrates",
    text:
      "Google Doc created: IR-2026-05-09-noah-patel. Pre-filled with timeline, IOCs, and the actions I just took. Link is in the actions log.",
    timestamp: "09:44:51",
  },
];

export const alerts: Alert[] = [
  {
    id: "a1",
    severity: "critical",
    username: "olivia.kim",
    eventType: "Brute force — Okta",
    sourceIp: "185.220.101.42",
    country: "Russia",
    timestamp: "09:42:18",
    confidence: 94,
  },
  {
    id: "a2",
    severity: "critical",
    username: "noah.patel",
    eventType: "Wire transfer anomaly",
    sourceIp: "41.190.6.12",
    country: "Nigeria",
    timestamp: "09:43:51",
    confidence: 97,
  },
  {
    id: "a3",
    severity: "high",
    username: "admin.chen",
    eventType: "RDP anomaly",
    sourceIp: "102.89.32.7",
    country: "Vietnam",
    timestamp: "09:44:09",
    confidence: 88,
  },
  {
    id: "a4",
    severity: "medium",
    username: "svc-deploy",
    eventType: "Service account anomaly",
    sourceIp: "10.4.20.18",
    country: "Internal",
    timestamp: "09:45:02",
    confidence: 76,
  },
];

export const suggestedActions: SuggestedAction[] = [
  {
    id: "s1",
    alertId: "a1",
    icon: "lock",
    title: "Lock olivia.kim account",
    description:
      "94% brute-force confidence from 185.220.101.42 (Russia, Tor exit). Recommend immediate session revoke + MFA reset.",
  },
  {
    id: "s2",
    alertId: "a3",
    icon: "freeze",
    title: "Quarantine admin.chen workstation",
    description:
      "RDP anomaly from Vietnam (102.89.32.7) outside normal hours. Recommend EDR isolate until analyst review.",
  },
  {
    id: "s3",
    alertId: "a2",
    icon: "mail",
    title: "Notify Finance lead — wire block",
    description:
      "noah.patel transfer was frozen mid-flight. Loop in finance@company.com so payment ops are aware before EOD.",
  },
];

export const actionsLog: ActionLogEntry[] = [
  {
    id: "act1",
    icon: "lock",
    description: "Account locked",
    detail: "noah.patel — Okta + banking portal sessions revoked",
    timestamp: "09:43:55",
    status: "done",
  },
  {
    id: "act2",
    icon: "freeze",
    description: "Transaction frozen",
    detail: "Wire $48,200 → external beneficiary (Lagos, NG)",
    timestamp: "09:44:02",
    status: "done",
  },
  {
    id: "act3",
    icon: "slack",
    description: "Slack message sent",
    detail: "#soc-incidents — paged on-call analyst",
    timestamp: "09:44:18",
    status: "done",
  },
  {
    id: "act4",
    icon: "mail",
    description: "Email sent",
    detail: "ciso@company.com · cc security-leads@company.com",
    timestamp: "09:44:34",
    status: "done",
  },
  {
    id: "act5",
    icon: "doc",
    description: "Google Doc created",
    detail: "IR-2026-05-09-noah-patel — shared with #soc",
    link: {
      label: "Open doc",
      href: "https://docs.google.com/document/d/IR-2026-05-09-noah-patel",
    },
    timestamp: "09:44:51",
    status: "done",
  },
];
