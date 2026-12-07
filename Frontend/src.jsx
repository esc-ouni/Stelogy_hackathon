import React, {useEffect, useState} from 'react';
import {createRoot} from 'react-dom/client';
import './style.css';

function App() {
  const [status, setStatus] = useState('Checking the API…');
  useEffect(() => {
    const controller = new AbortController();
    fetch('/api/health', {signal: controller.signal})
      .then(async response => {
        if (!response.ok || !(await response.json()).ok) throw new Error('Unhealthy API');
        setStatus('FastAPI and SQLite are ready.');
      })
      .catch(() => {
        if (!controller.signal.aborted) setStatus('The API is unavailable. Check the backend service.');
      });
    return () => controller.abort();
  }, []);
  return <main>
    <h1>RH Flow</h1>
    <p role="status">{status}</p>
  </main>;
}

createRoot(document.getElementById('root')).render(<App />);
