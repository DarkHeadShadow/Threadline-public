import { useEffect, useRef, useState } from 'react';
import { GlobalWorkerOptions, getDocument, type PDFDocumentProxy } from 'pdfjs-dist';
import pdfWorkerUrl from 'pdfjs-dist/build/pdf.worker.mjs?url';

GlobalWorkerOptions.workerSrc = pdfWorkerUrl;

/** Renders PDF pages to a <canvas> via pdf.js — no <iframe>/<object>/plugin, so the CSP ban on those still holds. */
export default function PdfPreview({ blob }: { blob: Blob }) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const docRef = useRef<PDFDocumentProxy | null>(null);
  const [page, setPage] = useState(1);
  const [numPages, setNumPages] = useState(0);
  const [zoom, setZoom] = useState(1);
  const [error, setError] = useState('');

  useEffect(() => {
    let active = true;
    let loadingTask: ReturnType<typeof getDocument> | null = null;
    // pdf.js's blob:/http streaming reader can fail (range requests aren't supported on blob: URLs),
    // so it gets the already-fetched bytes directly instead of a URL.
    blob.arrayBuffer().then((data) => {
      if (!active) return;
      loadingTask = getDocument({ data });
      return loadingTask.promise.then((doc) => {
        if (!active) { void loadingTask?.destroy(); return; }
        docRef.current = doc;
        setNumPages(doc.numPages);
        setPage(1);
      });
    }).catch((e: unknown) => { if (active) setError(e instanceof Error ? e.message : String(e)); });
    return () => { active = false; docRef.current = null; void loadingTask?.destroy(); };
  }, [blob]);

  useEffect(() => {
    const doc = docRef.current;
    const canvas = canvasRef.current;
    if (!doc || !canvas || !numPages) return;
    let active = true;
    doc.getPage(page).then(async (pdfPage) => {
      if (!active) return;
      const viewport = pdfPage.getViewport({ scale: zoom * (window.devicePixelRatio || 1) });
      canvas.width = viewport.width;
      canvas.height = viewport.height;
      canvas.style.width = `${viewport.width / (window.devicePixelRatio || 1)}px`;
      const context = canvas.getContext('2d');
      if (!context) return;
      await pdfPage.render({ canvas, canvasContext: context, viewport }).promise;
    }).catch((e: unknown) => { if (active) setError(e instanceof Error ? e.message : String(e)); });
    return () => { active = false; };
  }, [page, numPages, zoom]);

  if (error) return <p className="notice error" role="alert">{error}</p>;
  return (
    <div className="pdf-preview">
      <div className="pdf-toolbar">
        <button type="button" disabled={page <= 1} onClick={() => setPage((p) => p - 1)}>‹ Előző</button>
        <span className="muted">{numPages ? `${page}. / ${numPages} oldal` : 'Betöltés…'}</span>
        <button type="button" disabled={page >= numPages} onClick={() => setPage((p) => p + 1)}>Következő ›</button>
        <span className="pdf-toolbar-sep" />
        <button type="button" onClick={() => setZoom((z) => Math.max(0.5, z - 0.25))}>−</button>
        <span className="muted">{Math.round(zoom * 100)}%</span>
        <button type="button" onClick={() => setZoom((z) => Math.min(3, z + 0.25))}>+</button>
      </div>
      <div className="pdf-canvas-wrap"><canvas ref={canvasRef} /></div>
    </div>
  );
}
