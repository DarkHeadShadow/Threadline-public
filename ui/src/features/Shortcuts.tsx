import { Modal } from './PeopleOps';
import { useStore } from '../store';

const KEYS: [string, string][] = [
  ['↓ / ↑', 'A következő / előző üzenet kijelölése az idővonalon (a lista szélén a következő oldal betöltődik)'],
  ['N / Shift+N', 'Ugrás a következő / előző megjelölt üzenetre (a szűrők szerint, akkor is, ha még nincs betöltve)'],
  ['M', 'A kijelölt üzenet megjelölése / a jelölés levétele'],
  ['R', 'A kijelölt üzenet a jelentésbe (a Jelentésszerkesztő kiválasztott jelentésének Kijelölt anyagába)'],
  ['J', 'Jegyzet a kijelölt üzenethez (a jegyzetszerkesztő megnyílik, a kurzor oda kerül)'],
  ['Esc', 'A kijelölés megszüntetése (nyitott ablaknál az ablakot zárja be)'],
  ['Ctrl+L', 'Jegyzet írása közben: a kijelölt üzenetre mutató hivatkozás beszúrása'],
  ['Ctrl+Enter', 'Jegyzet írása közben: mentés'],
  ['Ctrl+K', 'Keresés az összes üzenetben'],
  ['?', 'Ez a lista'],
];

export function ShortcutsDialog({ onClose }: { onClose(): void }) {
  const setSection = useStore((s) => s.setSection);
  return (
    <Modal title="Gyorsbillentyűk" onClose={onClose}>
      <p className="muted">Az idővonal billentyűi akkor működnek, ha éppen nem egy szövegmezőbe gépelsz.</p>
      <table className="shortcuts">
        <tbody>
          {KEYS.map(([key, what]) => <tr key={key}><th><kbd>{key}</kbd></th><td>{what}</td></tr>)}
        </tbody>
      </table>
      <div className="actions">
        <button type="button" onClick={() => { setSection('help'); onClose(); }}>Teljes útmutató (Súgó)</button>
        <button type="button" className="primary" onClick={onClose}>Bezárás</button>
      </div>
    </Modal>
  );
}
