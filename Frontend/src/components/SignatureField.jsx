import React, { useRef, useState } from "react";

const MAX_UPLOAD_SIZE = 5 * 1024 * 1024;
const IMAGE_TYPES = ["image/png", "image/jpeg", "image/webp"];

function pointerPosition(event) {
  const canvas = event.currentTarget;
  const bounds = canvas.getBoundingClientRect();
  return {
    x: (event.clientX - bounds.left) * canvas.width / bounds.width,
    y: (event.clientY - bounds.top) * canvas.height / bounds.height,
  };
}

export default function SignatureField({ hasSignature, onChange, disabled, loading, onLoadingChange }) {
  const canvasRef = useRef(null);
  const stroke = useRef(null);
  const [error, setError] = useState("");

  function saveSignature(canvas) {
    onChange(canvas.toDataURL("image/png").split(",", 2)[1]);
  }

  function startStroke(event) {
    if (disabled || loading || stroke.current || event.button !== 0) return;
    const canvas = event.currentTarget;
    const context = canvas.getContext("2d");
    if (!context) return;
    const point = pointerPosition(event);
    stroke.current = { id: event.pointerId, point };
    canvas.setPointerCapture(event.pointerId);
    setError("");
    context.fillStyle = "#292344";
    context.strokeStyle = context.fillStyle;
    context.lineWidth = 4;
    context.lineCap = "round";
    context.beginPath();
    context.arc(point.x, point.y, 2, 0, Math.PI * 2);
    context.fill();
  }

  function extendStroke(event) {
    if (stroke.current?.id !== event.pointerId) return;
    const context = event.currentTarget.getContext("2d");
    const previous = stroke.current.point;
    const point = pointerPosition(event);
    context.beginPath();
    context.moveTo(previous.x, previous.y);
    context.lineTo(point.x, point.y);
    context.stroke();
    stroke.current.point = point;
  }

  function finishStroke(event) {
    if (stroke.current?.id !== event.pointerId) return;
    stroke.current = null;
    saveSignature(event.currentTarget);
  }

  function clearSignature() {
    const canvas = canvasRef.current;
    stroke.current = null;
    canvas.getContext("2d").clearRect(0, 0, canvas.width, canvas.height);
    onChange(null);
    setError("");
  }

  async function uploadSignature(event) {
    const file = event.target.files[0];
    event.target.value = "";
    if (!file || disabled || loading) return;
    if (!IMAGE_TYPES.includes(file.type) || file.size > MAX_UPLOAD_SIZE) {
      setError("Choose a PNG, JPEG, or WebP image up to 5 MB.");
      return;
    }

    const canvas = canvasRef.current;
    const url = URL.createObjectURL(file);
    stroke.current = null;
    onLoadingChange(true);
    setError("");
    try {
      const image = new Image();
      image.src = url;
      await image.decode();
      if (canvas !== canvasRef.current) return;
      if (image.naturalWidth * image.naturalHeight > 25_000_000) {
        setError("Choose a smaller signature image.");
        return;
      }
      const context = canvas.getContext("2d");
      const scale = Math.min((canvas.width - 24) / image.naturalWidth, (canvas.height - 24) / image.naturalHeight);
      const width = image.naturalWidth * scale;
      const height = image.naturalHeight * scale;
      context.clearRect(0, 0, canvas.width, canvas.height);
      context.drawImage(image, (canvas.width - width) / 2, (canvas.height - height) / 2, width, height);
      saveSignature(canvas);
    } catch {
      setError("This signature image could not be opened.");
    } finally {
      URL.revokeObjectURL(url);
      onLoadingChange(false);
    }
  }

  return (
    <fieldset className="signature-field" disabled={disabled || loading}>
      <legend>Signature <span>(optional)</span></legend>
      <p>Draw below or upload a PNG, JPEG, or WebP image.</p>
      <canvas
        ref={canvasRef}
        width={720}
        height={240}
        aria-label="Draw your signature"
        onPointerDown={startStroke}
        onPointerMove={extendStroke}
        onPointerUp={finishStroke}
        onPointerCancel={finishStroke}
        onLostPointerCapture={finishStroke}
      />
      <div className="signature-actions">
        <label className="button button-outline signature-upload">
          <input type="file" className="visually-hidden" accept={IMAGE_TYPES.join(",")} onChange={uploadSignature} />
          {loading ? "Loading image…" : "Upload image"}
        </label>
        <button type="button" className="button button-outline" disabled={!hasSignature} onClick={clearSignature}>Clear signature</button>
      </div>
      {error && <div className="message message-error" role="alert">{error}</div>}
    </fieldset>
  );
}
