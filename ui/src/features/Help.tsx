import { useEffect, useRef, useState } from 'react';

export const MANUAL_URL = './hasznalati-utmutato.html';

/** The manual's own stylesheet, moved from the page to the shadow root: :root and body become the host and the wrapper. */
export function scopeCss(css: string): string {
  return css.replace(/:root\s*\{/g, ':host {').replace(/(^|[\s,}])body(\s*[{,])/g, '$1.manual-body$2');
}

/** The user manual inside the app. It is the same file as docs/HASZNALATI-UTMUTATO.html (copied by the build), shown in a
 *  shadow root so its styles and the app's do not mix; its table-of-contents links scroll inside it. */
export function HelpView() {
  const host = useRef<HTMLDivElement>(null);
  const [error, setError] = useState('');
  useEffect(() => {
    const controller = new AbortController();
    fetch(MANUAL_URL, { signal: controller.signal })
      .then((r) => { if (!r.ok) throw new Error(`Az útmutató nem tölthető be (${r.status}).`); return r.text(); })
      .then((text) => {
        const el = host.current;
        if (!el) return;
        const doc = new DOMParser().parseFromString(text, 'text/html');
        const root = el.shadowRoot ?? el.attachShadow({ mode: 'open' });
        const style = document.createElement('style');
        style.textContent = scopeCss([...doc.querySelectorAll('style')].map((s) => s.textContent ?? '').join('\n'))
          + '\n:host { display: block; } .manual-body { margin: 0 auto; }';
        const body = document.createElement('div');
        body.className = 'manual-body';
        body.append(...[...doc.body.childNodes].map((n) => document.importNode(n, true)));
        root.replaceChildren(style, body);
        root.addEventListener('click', (event) => {
          const link = (event.target as Element | null)?.closest?.('a[href^="#"]');
          if (!link) return;
          event.preventDefault();
          root.getElementById(link.getAttribute('href')!.slice(1))?.scrollIntoView({ behavior: 'smooth', block: 'start' });
        });
      })
      .catch((e: unknown) => { if (!controller.signal.aborted) setError(e instanceof Error ? e.message : String(e)); });
    return () => controller.abort();
  }, []);
  return (
    <section className="help-view">
      <div className="help-bar">
        <strong>Használati útmutató</strong>
        <a className="link" href={MANUAL_URL} target="_blank" rel="noopener noreferrer" title="A rendszer böngészőjében, ahonnan ki is nyomtatható">Megnyitás böngészőben (nyomtatáshoz) ↗</a>
      </div>
      {error && <p className="notice error">{error}</p>}
      <div className="help-page" ref={host} />
    </section>
  );
}
