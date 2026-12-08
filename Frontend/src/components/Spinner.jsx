import React from "react";

export default function Spinner({ label = "Loading…" }) {
  return (
    <span className="loading-indicator" role="status">
      <span className="loading-spinner" aria-hidden="true" />
      {label}
    </span>
  );
}
