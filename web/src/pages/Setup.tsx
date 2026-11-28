import type { ReactElement } from "react";

import { GarminKeyForm } from "../shell/GarminKeyForm";

export function Setup(): ReactElement {
  return (
    <>
      <div>
        <p className="label">Step 1</p>
        <h1 className="page-title">Connect Garmin</h1>
      </div>
      <p className="intro">
        The app reads your activities and health data through Garmin&apos;s
        official Personal API. It never sends anything to your watch. Create a
        key in the Garmin developer portal and paste it here.
      </p>
      <GarminKeyForm />
    </>
  );
}
