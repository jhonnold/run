import { useId, useState } from "react";
import type { ReactElement, SubmitEvent } from "react";

import { formatDate } from "../format";
import { useGarmin } from "../garmin";

interface GarminKeyFormProps {
  /** Called after Garmin accepts the key and the shared connection is updated. */
  onConnected?: () => void;
}

type Result =
  | { kind: "idle" }
  | { kind: "testing" }
  | { kind: "connected"; expiresOn: string }
  | { kind: "error"; message: string };

export function GarminKeyForm({
  onConnected,
}: GarminKeyFormProps): ReactElement {
  const { connect } = useGarmin();
  const id = useId();
  const [apiKey, setApiKey] = useState("");
  const [expiresOn, setExpiresOn] = useState("");
  const [result, setResult] = useState<Result>({ kind: "idle" });

  function submit(event: SubmitEvent<HTMLFormElement>): void {
    event.preventDefault();
    setResult({ kind: "testing" });
    connect(apiKey, expiresOn).then(
      () => {
        setApiKey("");
        setResult({ kind: "connected", expiresOn });
        onConnected?.();
      },
      (error: unknown) => {
        const message =
          error instanceof Error ? error.message : "Unknown error.";
        setResult({ kind: "error", message });
      },
    );
  }

  return (
    <form className="key-form" onSubmit={submit}>
      <div className="field">
        <label htmlFor={`${id}-key`}>Personal API key</label>
        <input
          id={`${id}-key`}
          className="input"
          type="password"
          autoComplete="off"
          required
          value={apiKey}
          onChange={(event) => {
            setApiKey(event.target.value);
          }}
        />
      </div>
      <div className="field">
        <label htmlFor={`${id}-expires`}>Expires on</label>
        <input
          id={`${id}-expires`}
          className="input"
          type="date"
          required
          value={expiresOn}
          onChange={(event) => {
            setExpiresOn(event.target.value);
          }}
        />
        <span className="hint">
          Garmin Connect shows this date next to the key.
        </span>
      </div>
      <div className="key-form__actions">
        <button
          type="submit"
          className="button"
          disabled={result.kind === "testing"}
        >
          {result.kind === "testing" ? "Testing…" : "Test connection"}
        </button>
        <ResultLine result={result} />
      </div>
    </form>
  );
}

function ResultLine({ result }: { result: Result }): ReactElement | null {
  switch (result.kind) {
    case "idle":
    case "testing":
      return null;
    case "connected":
      return (
        <span role="status" className="key-form__ok">
          Connected · key expires {formatDate(result.expiresOn)}
        </span>
      );
    case "error":
      return (
        <span role="alert" className="key-form__error">
          {result.message}
        </span>
      );
  }
}
