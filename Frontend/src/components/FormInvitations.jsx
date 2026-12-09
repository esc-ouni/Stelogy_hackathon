import React, { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import Spinner from "./Spinner.jsx";

export default function FormInvitations({ path, token, request, canSend = false }) {
  const [invitations, setInvitations] = useState(null);
  const [email, setEmail] = useState("");
  const [busy, setBusy] = useState(false);
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");

  useEffect(() => {
    let active = true;
    request(path, { token })
      .then((result) => { if (active) setInvitations(result); })
      .catch((failure) => { if (active) setError(failure.message); });
    return () => { active = false; };
  }, [path, token, request]);

  async function sendInvitation(event) {
    event.preventDefault();
    setBusy(true);
    setNotice("");
    setError("");
    try {
      const sent = await request(path, { token, method: "POST", body: JSON.stringify({ email }) });
      setInvitations((current) => [sent, ...(current || [])]);
      setEmail("");
      setNotice("Invitation sent.");
    } catch (failure) {
      setError(failure.message);
    } finally {
      setBusy(false);
    }
  }

  return (
    <section className="upload-card employer-invite-card">
      {canSend && <>
        <div className="upload-card-heading"><div><h2>Email this form</h2><p className="muted">The requester receives a private link and verifies their email when they submit.</p></div></div>
        <form className="assignment-form" onSubmit={sendInvitation}>
          <label htmlFor="recipient-email">Requester email</label>
          <div className="invite-link-row">
            <input id="recipient-email" type="email" value={email} onChange={(event) => setEmail(event.target.value)} required placeholder="name@company.com" />
            <button className="button button-primary" type="submit" disabled={busy || !invitations}>{busy ? "Sending…" : "Send invitation"}</button>
          </div>
        </form>
      </>}
      {error && <div className="message message-error" role="alert">{error}</div>}
      {notice && <div className="message message-info" role="status">{notice}</div>}
      <div className="assignment-list">
        <h3>Invitations</h3>
        {!invitations && !error && <Spinner label="Loading invitations…" />}
        {invitations?.map((invitation) => (
          <div className="assignment-row" key={invitation.id}>
            <span><strong>{invitation.recipient_email}</strong>{invitation.first_name && <small>{invitation.first_name} {invitation.last_name}</small>}</span>
            {invitation.review_submission_id
              ? <Link className="button button-outline" to={`/reviews/${invitation.review_submission_id}`}>Review response</Link>
              : <span className={`status-pill ${invitation.status}`}>{invitation.status === "in_progress" ? "In progress" : invitation.status === "submitted" ? "Submitted" : "Sent"}</span>}
          </div>
        ))}
        {invitations?.length === 0 && <p className="preview-empty">No invitations sent yet.</p>}
      </div>
    </section>
  );
}
