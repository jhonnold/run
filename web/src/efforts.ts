/** The standard distances of a best effort, shortest first. */
export const EFFORT_DISTANCES = [
  "quarter_mile",
  "half_mile",
  "mile",
  "two_miles",
  "5k",
  "8k",
  "10k",
  "15k",
  "half_marathon",
  "marathon",
] as const;
export type EffortDistance = (typeof EFFORT_DISTANCES)[number];

export const DISTANCE_NAMES: Record<EffortDistance, string> = {
  quarter_mile: "¼ mi",
  half_mile: "½ mi",
  mile: "1 mi",
  two_miles: "2 mi",
  "5k": "5K",
  "8k": "8K",
  "10k": "10K",
  "15k": "15K",
  half_marathon: "Half marathon",
  marathon: "Marathon",
};
