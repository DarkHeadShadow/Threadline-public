import { useEffect, useRef, useState } from 'react';
import { hasToken, type Status } from './api';
import { useApi, DetailPanel, ImportView, PeopleSidebar, SearchView, SettingsView, SourcesView, StatusBar } from './features/Views';
import { PersonTimeline } from './features/Timeline';
import { BrandMark } from './kit/BrandMark';
import { ReportsView } from './features/Reports';
import { OperationsView, PersonHeader, SuggestionsView } from './features/PeopleOps';
import { NotesView } from './features/Notes';
import { MarksView } from './features/Marks';
import { KeywordsView } from './features/Keywords';
import { DuplicatesView } from './features/Duplicates';
import { CallsPage } from './features/Calls';
import { OverviewView } from './features/Overview';
import { NetworkView } from './features/Network';
import { ChangesView } from './features/Changes';
import { CaseButtons, CaseStatusBanner, CasesView } from './features/Cases';
import { HelpView } from './features/Help';
import { EntitiesView } from './features/Entities';
import { ImagesMetaView } from './features/ImageMeta';
import { ChronologyView } from './features/Chronology';
import { SimilarView } from './features/Similar';
import { OcrView } from './features/Ocr';
import { SpeechView } from './features/Speech';
import { WorklistView } from './features/Worklist';
import { UnsentView } from './features/Unsent';
import { SharedIdsView } from './features/SharedIds';
import { ReportBuilderView } from './features/ReportBuilder';
import { CompareView } from './features/Compare';
import { TermsView } from './features/TermsTime';
import { GroupHeader, GroupsView } from './features/Groups';
import { ActivityView } from './features/Activity';
import { AuditView } from './features/Audit';
import { ShortcutsDialog } from './features/Shortcuts';
import { useStore, type Section } from './store';

const RAIL_KEY = 'threadline.rail';

type RailItem = { id: Section; label: string; glyph: string };
/** The menu in the order of an investigation: the case, then the steps from taking in the evidence to handing over the
 *  result; the authenticity log and the program's own pages last. The numbered steps are the usual order, not a rule. */
const RAIL_GROUPS: { title: string; about: string; items: RailItem[] }[] = [
  { title: 'Ügy', about: 'Az ügy adatai és állapota', items: [
    { id: 'overview', label: 'Áttekintés', glyph: '🏠' },
    { id: 'cases', label: 'Ügyek', glyph: '📁' },
  ] },
  { title: '1. Beolvasás', about: 'A bizonyítékok beolvasása és a források ellenőrzése', items: [
    { id: 'import', label: 'Importálás', glyph: '⇪' },
    { id: 'sources', label: 'Források', glyph: '🗂' },
  ] },
  { title: '2. Feldolgozás', about: 'Gépi előkészítés: szöveg a képekből, hangból; azonos fájlok – a hosszú futásokat érdemes korán indítani', items: [
    { id: 'ocr', label: 'Szöveg a képeken', glyph: '🔤' },
    { id: 'speech', label: 'Hangüzenetek átirata', glyph: '🎙' },
    { id: 'duplicates', label: 'Azonos fájlok', glyph: '⧉' },
  ] },
  { title: '3. Személyek', about: 'Ki kicsoda: fiókok összevonása személyekké, azonosítók', items: [
    { id: 'persons', label: 'Személyek', glyph: '👤' },
    { id: 'suggestions', label: 'Összevonási javaslatok', glyph: '🔗' },
    { id: 'operations', label: 'Személy-műveletek', glyph: '↺' },
  ] },
  { title: '4. Feltérképezés', about: 'Ki kivel, mikor, mennyit: a kapcsolatok és a ritmus áttekintése', items: [
    { id: 'network', label: 'Kapcsolati háló', glyph: '🕸' },
    { id: 'groups', label: 'Csoportok', glyph: '👥' },
    { id: 'shared-ids', label: 'Közös adatok', glyph: '⛓' },
    { id: 'compare', label: 'Két személy összevetése', glyph: '⚖' },
    { id: 'activity', label: 'Aktivitási térkép', glyph: '🔥' },
    { id: 'changes', label: 'Változások', glyph: '📈' },
    { id: 'calls', label: 'Hívások', glyph: '📞' },
    { id: 'unsent', label: 'Visszavont üzenetek', glyph: '↶' },
  ] },
  { title: '5. Átvizsgálás', about: 'A tartalom átnézése: üzenetek, keresések, kinyert adatok, képek', items: [
    { id: 'timeline', label: 'Idővonal', glyph: '🕑' },
    { id: 'search', label: 'Keresés', glyph: '🔎' },
    { id: 'keywords', label: 'Kulcsszólisták', glyph: '🏷' },
    { id: 'entities', label: 'Kinyert adatok', glyph: '🧾' },
    { id: 'terms', label: 'Kifejezések időben', glyph: '🔤' },
    { id: 'images', label: 'Képek metaadatai', glyph: '📷' },
    { id: 'similar', label: 'Hasonló képek', glyph: '🖼' },
  ] },
  { title: '6. Értékelés', about: 'A lényeges üzenetek kiválasztása, megjegyzések, az események sorrendje, a gépi szövegek ellenőrzése', items: [
    { id: 'marks', label: 'Megjelölt üzenetek', glyph: '★' },
    { id: 'notes', label: 'Jegyzetek', glyph: '📝' },
    { id: 'chronology', label: 'Kronológia', glyph: '🗓' },
    { id: 'review', label: 'Szövegek ellenőrzése', glyph: '☑' },
  ] },
  { title: '7. Jelentés, átadás', about: 'Jelentések, exportok, átadási csomag', items: [
    { id: 'report-builder', label: 'Jelentésszerkesztő', glyph: '🧩' },
    { id: 'reports', label: 'Jelentések', glyph: '📄' },
  ] },
  { title: 'Hitelesség, program', about: 'Az audit napló, a beállítások és a súgó', items: [
    { id: 'audit', label: 'Audit', glyph: '🛡' },
    { id: 'settings', label: 'Beállítások', glyph: '⚙' },
    { id: 'help', label: 'Súgó', glyph: '❓' },
  ] },
];

/** The shared timeline's header: whose messages these are, each name opening that person's own timeline. */
function SharedHeader({ personIds, title }: { personIds: number[]; title: string }) {
  const openPerson = useStore((s) => s.openPerson);
  const names = title.split(' + ');
  return (
    <header className="person-header shared-header">
      <h2>Közös idővonal</h2>
      <p className="muted">
        {personIds.map((id, i) => (
          <span key={id}>{i > 0 && ' + '}<button type="button" className="link" onClick={() => openPerson(id, names[i] ?? `#${id}`)}>{names[i] ?? `#${id}`}</button></span>
        ))}
        {' · '}az üzeneteik egy idővonalon, időrendben; egy közös csoportos üzenet egyszer szerepel. A buborékon a beszélgetés neve is látszik.
      </p>
    </header>
  );
}

function Content() {
  const section = useStore((s) => s.section);
  const tabs = useStore((s) => s.tabs);
  const activeTab = useStore((s) => s.activeTab);
  const tab = tabs.find((t) => t.id === activeTab);
  if (section === 'sources') return <SourcesView />;
  if (section === 'import') return <ImportView />;
  if (section === 'audit') return <AuditView />;
  if (section === 'reports') return <ReportsView />;
  if (section === 'notes') return <NotesView />;
  if (section === 'marks') return <MarksView />;
  if (section === 'keywords') return <KeywordsView />;
  if (section === 'duplicates') return <DuplicatesView />;
  if (section === 'calls') return <CallsPage />;
  if (section === 'overview') return <OverviewView />;
  if (section === 'network') return <NetworkView />;
  if (section === 'changes') return <ChangesView />;
  if (section === 'help') return <HelpView />;
  if (section === 'cases') return <CasesView />;
  if (section === 'entities') return <EntitiesView />;
  if (section === 'images') return <ImagesMetaView />;
  if (section === 'chronology') return <ChronologyView />;
  if (section === 'similar') return <SimilarView />;
  if (section === 'ocr') return <OcrView />;
  if (section === 'speech') return <SpeechView />;
  if (section === 'review') return <WorklistView />;
  if (section === 'unsent') return <UnsentView />;
  if (section === 'shared-ids') return <SharedIdsView />;
  if (section === 'report-builder') return <ReportBuilderView />;
  if (section === 'compare') return <CompareView />;
  if (section === 'terms') return <TermsView />;
  if (section === 'groups') return <GroupsView />;
  if (section === 'activity') return <ActivityView />;
  if (section === 'operations') return <OperationsView />;
  if (section === 'suggestions') return <SuggestionsView />;
  if (section === 'settings') return <SettingsView />;
  if (tab?.kind === 'person' && tab.personId !== undefined) return <div className="person-view" key={tab.id}><PersonHeader personId={tab.personId} /><PersonTimeline personId={tab.personId} personName={tab.title} /></div>;
  if (tab?.kind === 'conversation' && tab.conversationId !== undefined) return (
    <div className="person-view" key={tab.id}>
      <GroupHeader conversationId={tab.conversationId} />
      <PersonTimeline personId={{ conversation: tab.conversationId }} personName={tab.title} />
    </div>
  );
  if (tab?.kind === 'shared' && tab.personIds?.length) return (
    <div className="person-view" key={tab.id}>
      <SharedHeader personIds={tab.personIds} title={tab.title} />
      <PersonTimeline personId={tab.personIds} personName={tab.title} />
    </div>
  );
  if (tab?.kind === 'search') return <SearchView key={tab.id} initialQuery={tab.query ?? ''} />;
  if (section === 'search') return <SearchView initialQuery="" />;
  return <OverviewView />;
}

export function App() {
  const { section, setSection, tabs, activeTab, activateTab, closeTab, openSearch } = useStore();
  const [query, setQuery] = useState('');
  const searchBox = useRef<HTMLInputElement>(null);
  const { data: status } = useApi<Status>('/status');
  const setCaseKey = useStore((s) => s.setCaseKey);
  useEffect(() => { if (status?.case_key) setCaseKey(status.case_key); }, [status?.case_key, setCaseKey]);
  const shortcutsOpen = useStore((s) => s.shortcutsOpen);
  const setShortcutsOpen = useStore((s) => s.setShortcutsOpen);
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== '?' || e.ctrlKey || e.altKey || e.metaKey) return;
      const target = e.target;
      if (target instanceof Element && target.closest('input, textarea, select, [contenteditable="true"]')) return;
      e.preventDefault();
      setShortcutsOpen(true);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [setShortcutsOpen]);
  // The menu: open shows each item with its name, closed only the icons; remembered between runs.
  const [railOpen, setRailOpen] = useState(() => { try { return localStorage.getItem(RAIL_KEY) !== 'closed'; } catch { return true; } });
  const toggleRail = () => setRailOpen((open) => { try { localStorage.setItem(RAIL_KEY, open ? 'closed' : 'open'); } catch { /* storage blocked */ } return !open; });

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') {
        event.preventDefault();
        searchBox.current?.focus();
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);

  if (!hasToken()) {
    return <main className="gate"><h1 className="brand"><BrandMark size={44} />Threadline</h1><p>Hiányzik a hozzáférési kulcs. Indítsd a programot a <code>python -m threadline.app</code> paranccsal, és használd az általa kiírt címet.</p></main>;
  }

  return (
    <div className={`shell${railOpen ? ' rail-open' : ''}`}>
      <header className="titlebar">
        <span className="brand"><BrandMark size={20} />Threadline</span>
        <CaseButtons />
        <form className="global-search" onSubmit={(e) => { e.preventDefault(); if (query.trim()) { openSearch(query.trim()); setQuery(''); } }}>
          <input ref={searchBox} type="search" value={query} onChange={(e) => setQuery(e.target.value)} placeholder="Keresés az összes üzenetben (Ctrl+K)" aria-label="Globális keresés" />
        </form>
      </header>
      <nav className="rail" aria-label="Fő navigáció">
        <button type="button" className="rail-toggle" aria-expanded={railOpen} title={railOpen ? 'Menü összecsukása' : 'Menü kinyitása'}
          aria-label={railOpen ? 'Menü összecsukása' : 'Menü kinyitása'} onClick={toggleRail}>
          <span className="rail-glyph" aria-hidden="true">{railOpen ? '«' : '»'}</span><span className="rail-label">Menü</span>
        </button>
        {RAIL_GROUPS.map((group) => (
          <div key={group.title} className="rail-group" role="group" aria-label={group.title}>
            <div className="rail-group-title" title={group.about} aria-hidden="true">{group.title}</div>
            {group.items.map((item) => (
              <button key={item.id} type="button" className={section === item.id ? 'active' : ''} title={item.label} aria-label={item.label} aria-current={section === item.id} onClick={() => setSection(item.id)}>
                <span className="rail-glyph" aria-hidden="true">{item.glyph}</span><span className="rail-label" aria-hidden="true">{item.label}</span>
              </button>
            ))}
          </div>
        ))}
      </nav>
      {shortcutsOpen && <ShortcutsDialog onClose={() => setShortcutsOpen(false)} />}
      <PeopleSidebar />
      <main className="main">
        <CaseStatusBanner />
        {status && status.messages > 0 && !status.owner_recognized && (
          <div className="owner-banner" role="status">
            A saját fiók nem ismerhető fel biztosan, ezért az irány (küldött/kapott) nem pontos.
            <button type="button" onClick={() => setSection('settings')}>Beállítás</button>
          </div>
        )}
        <div className="tabs" role="tablist">
          {tabs.map((t) => (
            <div key={t.id} className={`tab ${t.id === activeTab ? 'active' : ''}`} role="presentation">
              <button type="button" role="tab" aria-selected={t.id === activeTab} onClick={() => { activateTab(t.id); setSection(t.kind === 'search' ? 'search' : 'timeline'); }}>{t.title}</button>
              <button type="button" className="close" aria-label={`${t.title} bezárása`} onClick={() => closeTab(t.id)}>×</button>
            </div>
          ))}
        </div>
        <div className="content"><Content /></div>
      </main>
      <DetailPanel />
      <StatusBar />
    </div>
  );
}
