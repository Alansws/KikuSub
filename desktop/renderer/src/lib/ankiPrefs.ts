const ANKI_PREFS_KEY = 'kikusub.anki.v1';

export interface AnkiPrefs {
  deckName: string;
  modelName: string;
  allowDuplicate: boolean;
}

const DEFAULT_PREFS: AnkiPrefs = {
  deckName: 'Default',
  modelName: 'Basic',
  allowDuplicate: false,
};

export function loadAnkiPrefs(): AnkiPrefs {
  try {
    const raw = localStorage.getItem(ANKI_PREFS_KEY);
    if (!raw) return { ...DEFAULT_PREFS };
    const parsed = JSON.parse(raw) as Partial<AnkiPrefs>;
    return {
      deckName: typeof parsed.deckName === 'string' && parsed.deckName.trim() ? parsed.deckName.trim() : DEFAULT_PREFS.deckName,
      modelName: typeof parsed.modelName === 'string' && parsed.modelName.trim() ? parsed.modelName.trim() : DEFAULT_PREFS.modelName,
      allowDuplicate: Boolean(parsed.allowDuplicate),
    };
  } catch {
    return { ...DEFAULT_PREFS };
  }
}

export function saveAnkiPrefs(patch: Partial<AnkiPrefs>): AnkiPrefs {
  const next = { ...loadAnkiPrefs(), ...patch };
  try {
    localStorage.setItem(ANKI_PREFS_KEY, JSON.stringify(next));
  } catch {
    // 忽略隐私模式或配额异常
  }
  return next;
}
