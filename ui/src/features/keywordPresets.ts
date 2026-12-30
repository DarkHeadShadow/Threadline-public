/** Ready-made keyword lists: opened in the editor, so they can be changed before they are saved. Terms follow the list
 *  rules (a trailing * allows any ending, several words are a phrase; case and accents do not matter). They are starting
 *  points for typical patterns, not a verdict: a hit is a message to read. */
export interface KeywordPreset { key: string; name: string; about: string; terms: string[] }

export const PRESETS: KeywordPreset[] = [
  {
    key: 'crypto', name: 'Kriptovaluta', about: 'pénznemek, tőzsdék, tárcák, kifejezések',
    terms: [
      '# pénznemek', 'kript*', 'crypto*', 'bitcoin*', 'btc', 'ethereum*', 'eth', 'usdt', 'tether', 'usdc', 'litecoin*', 'ltc', 'dogecoin*', 'doge',
      'monero*', 'xmr', 'solana*', 'tron*', 'trx', 'xrp', 'ripple', 'bnb', 'altcoin*', 'stablecoin*', 'token*', 'coin*',
      '# tőzsdék, tárcák, szolgáltatások', 'binance*', 'coinbase*', 'kraken*', 'bybit*', 'okx', 'kucoin*', 'bitstamp*', 'bitpanda*', 'revolut*',
      'metamask*', 'trust wallet', 'exodus', 'ledger*', 'trezor*', 'phantom', 'electrum', 'tárc*', 'wallet*',
      '# műveletek, kifejezések', 'seed', 'seed phrase', 'mnemonic', 'privát kulcs*', 'private key', 'blockchain*', 'blokklánc*', 'bányász*', 'mining',
      'staking', 'airdrop*', 'tranzakció*', 'txid', 'hash', 'p2p', 'atm', 'mixer*', 'tumbler*', 'shitcoin*', 'nft*', 'defi',
    ],
  },
  {
    key: 'channel', name: 'Csatornaváltás', about: 'átterelés másik alkalmazásra, számra, szóbeli közlésre',
    terms: [
      '# másik alkalmazás', 'telegram*', 'signal*', 'threema', 'wickr', 'session', 'wire', 'element', 'snapchat*', 'snap',
      'whatsapp*', 'viber*', 'instagram*', 'insta', 'dm', 'privátba*', 'priviben', 'privát üzenet*',
      '# titkos / eltűnő üzenetek', 'titkos chat*', 'titkos csevegés*', 'secret chat', 'eltűnő üzenet*', 'önmegsemmisít*', 'titkosít*',
      '# másik telefon, szám', 'másik telefon*', 'másik szám*', 'új szám*', 'új telefon*', 'kártyás telefon*', 'feltöltőkártyá*', 'kártyás szám*',
      'céges telefon*', 'második telefon*', 'tartalék telefon*',
      '# ne itt / szóban', 'ne itt', 'ne ide írj*', 'ne ide írd', 'írj máshol', 'írj ott', 'ott írj', 'ne írj', 'ne írd le', 'ne írjunk', 'ne itt beszéljük',
      'hívj fel', 'felhívlak', 'szóban', 'élőben mondom', 'személyesen mondom', 'majd elmondom', 'nem telefonba*', 'nem telefonon',
    ],
  },
  {
    key: 'traces', name: 'Nyomeltüntetés', about: 'törlés, titoktartás, mentések, a nyomozás emlegetése',
    terms: [
      '# törlés', 'töröld*', 'töröl*', 'kitöröl*', 'törlöm', 'töröltem', 'töröld ki', 'töröld le', 'törölj mindent', 'töröld a beszélgetés*',
      'töröld az üzenet*', 'ürítsd*', 'formáz*', 'gyári visszaállít*', 'gyári beállítás*', 'visszaállítom', 'nyomtalan*', 'eltüntet*', 'megsemmisít*',
      '# titoktartás', 'senkinek ne*', 'ne szólj', 'ne mondd el', 'maradjon köztünk', 'köztünk marad*', 'titok*', 'ne tudja meg', 'nem tudhatja',
      'erről hallgass', 'hallgass*', 'ne mutasd', 'ne mutogasd',
      '# mentések, képernyőképek', 'ne mentsd', 'ne mentsd el', 'képernyőkép*', 'screenshot*', 'kép a képernyőről', 'archív*', 'biztonsági mentés*',
      'felhő*', 'icloud', 'google drive', 'backup',
      '# hatóság, nyomozás', 'rendőr*', 'zsaru*', 'nyomoz*', 'lehallgat*', 'feljelent*', 'ügyész*', 'bíróság*', 'bizonyíték*', 'tanú', 'tanúk', 'tanúként', 'tanúvallomás*', 'tanúskod*', 'ügyvéd*',
    ],
  },
  {
    key: 'meeting', name: 'Találkozó-szervezés', about: 'időpont, helyszín, odamenetel, helymegosztás',
    terms: [
      '# találkozó', 'találkoz*', 'találka', 'összefut*', 'ott leszek', 'odamegyek', 'odaérek', 'odaértem', 'itt vagyok', 'megérkeztem', 'várlak', 'várj meg',
      'várj rám', 'megvárlak', 'megyek érted', 'felveszlek', 'elviszlek', 'elhozlak', 'kijössz', 'lejössz', 'gyere le', 'gyere ki',
      '# hol, mikor', 'hol vagy', 'merre vagy', 'hol találkoz*', 'mikor jössz', 'mikor érsz', 'mikor indulsz', 'hány órakor', 'mennyi idő múlva',
      'helyszín*', 'küldd a címet', 'küldöm a címet', 'mi a címed', 'mi a cím', 'írd meg a címet', 'küldd el a címet', 'parkoló*', 'benzinkút*', 'megálló*', 'pályaudvar*', 'bevásárlóközpont*', 'pláza*',
      '# helymegosztás', 'lokáció*', 'location', 'helymegosztás*', 'megosztom a helyem', 'élő hely*', 'élő helymegosztás', 'pin', 'gps', 'koordinát*',
      'google maps', 'térkép*',
    ],
  },
];

export const presetText = (p: KeywordPreset): string => p.terms.join('\n');
