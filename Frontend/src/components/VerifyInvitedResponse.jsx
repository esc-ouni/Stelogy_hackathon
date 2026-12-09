import React, { useEffect, useState } from "react";
import Spinner from "./Spinner.jsx";

export default function VerifyInvitedResponse({ path, invitation, request, FormEntry, onComplete }) {
  const [form, setForm] = useState(null);
  const [draft, setDraft] = useState(null);
  const [firstName, setFirstName] = useState("");
  const [lastName, setLastName] = useState("");
  const [phone, setPhone] = useState("");
  const [code, setCode] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  useEffect(() => {
    let active = true;
    request(`${path}/blank-form`)
      .then((result) => { if (active) setForm(result); })
      .catch((failure) => { if (active) setError(failure.message); });
    return () => { active = false; };
  }, [path, request]);

  function emailCode(responseDraft) {
    return request(`${path}/request-code`, { method: "POST", body: JSON.stringify(responseDraft) });
  }

  async function requestCode(submission) {
    const responseDraft = { ...submission, first_name: firstName, last_name: lastName, phone: phone || undefined };
    await emailCode(responseDraft);
    setDraft(responseDraft);
    setError("");
    setNotice("");
  }

  async function verifyAndSubmit(event) {
    event.preventDefault();
    setBusy(true);
    setError("");
    setNotice("");
    try {
      const receipt = await request(form.submission_url, {
        method: "POST", body: JSON.stringify({ draft, code }),
      });
      onComplete(receipt);
    } catch (failure) {
      setError(failure.message);
    } finally {
      setBusy(false);
    }
  }

  async function resendCode() {
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await emailCode(draft);
      setCode("");
      setNotice("A new code was sent.");
    } catch (failure) {
      setError(failure.message);
    } finally {
      setBusy(false);
    }
  }

  if (!form) return error ? <div className="message message-error" role="alert">{error}</div> : <Spinner label="Loading invitation…" />;

  return (
    <>
      <h1>{form.title}</h1>
      <div hidden={Boolean(draft)}>
        {form.description && <p className="muted">{form.description}</p>}
        <FormEntry fields={form.fields} onSubmit={requestCode} submitLabel="Send verification code">
          <div className="preview-field"><label htmlFor="requester-first">First name</label><input id="requester-first" value={firstName} onChange={(event) => setFirstName(event.target.value)} maxLength={100} required /></div>
          <div className="preview-field"><label htmlFor="requester-last">Last name</label><input id="requester-last" value={lastName} onChange={(event) => setLastName(event.target.value)} maxLength={100} required /></div>
          {!form.fields.some((field) => field.type === "phone") && (
            <div className="preview-field">
              <label htmlFor="requester-phone">Contact phone (optional)</label>
              <input id="requester-phone" type="tel" autoComplete="tel" value={phone} onChange={(event) => setPhone(event.target.value)} maxLength={40} />
            </div>
          )}
        </FormEntry>
      </div>
      {draft && (
        <>
          <p className="muted">Enter the 8-digit code sent to {invitation.recipient_hint} to submit your response.</p>
          <form className="preview-form" onSubmit={verifyAndSubmit}>
            <div className="preview-field">
              <label htmlFor="submit-code">Verification code</label>
              <input id="submit-code" value={code} onChange={(event) => setCode(event.target.value)} inputMode="numeric" pattern="[0-9]{8}" autoComplete="one-time-code" maxLength={8} required />
            </div>
            <button className="button button-primary" type="submit" disabled={busy}>Verify and submit</button>
          </form>
          <div className="template-actions">
            <button className="button button-outline" type="button" disabled={busy} onClick={resendCode}>Resend code</button>
            <button className="button button-outline" type="button" disabled={busy} onClick={() => { setDraft(null); setCode(""); setError(""); setNotice(""); }}>Edit answers</button>
          </div>
          {error && <div className="message message-error" role="alert">{error}</div>}
          {notice && <div className="message message-info" role="status">{notice}</div>}
        </>
      )}
    </>
  );
}
