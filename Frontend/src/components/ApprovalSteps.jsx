import React from "react";

const labels = { pending: "Pending", approved: "Approved", rejected: "Rejected" };

export default function ApprovalSteps({ review, showDates = false }) {
  if (!review?.af_status) return null;
  const stages = [
    ["HR", review.hr_status, review.hr_decided_at],
    ["AF", review.af_status, review.af_decided_at],
  ];
  return (
    <ul className="approval-steps" aria-label="Approval progress">
      {stages.map(([role, status, date]) => (
        <li key={role}>
          <strong>{role}</strong> {review.status === "rejected" && status === "pending" ? "Closed" : labels[status]}
          {showDates && date && <> · <time dateTime={date}>{new Date(date).toLocaleString()}</time></>}
        </li>
      ))}
    </ul>
  );
}
