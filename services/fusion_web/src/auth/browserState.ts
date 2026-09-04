const CURRENT_USER_KEY = ['biomni', 'fusion', 'currentUserId'].join('.');
const STORAGE_PREFIX = ['biomni', 'fusion'].join('.');

export function setCurrentAuthUserId(userId: string): void {
  try {
    localStorage.setItem(CURRENT_USER_KEY, userId);
  } catch {
    // Hardened browsers may block localStorage; user-scoped persistence is best-effort.
  }
}

export function getCurrentAuthUserId(): string {
  try {
    return localStorage.getItem(CURRENT_USER_KEY) || 'user-local-dev';
  } catch {
    return 'user-local-dev';
  }
}

export function storageNamespace(userId = getCurrentAuthUserId()): string {
  return `${STORAGE_PREFIX}.${userId}`;
}

export function localStorageKeyForUser(key: string, userId = getCurrentAuthUserId()): string {
  return `${storageNamespace(userId)}.${key}`;
}

export function clearSensitiveUserScopedStorage(userId = getCurrentAuthUserId()): void {
  try {
    const prefix = `${storageNamespace(userId)}.`;
    for (let index = localStorage.length - 1; index >= 0; index -= 1) {
      const key = localStorage.key(index);
      if (key?.startsWith(prefix)) localStorage.removeItem(key);
    }
  } catch {
    // Best-effort cleanup; logout also hard-navigates to reset memory state.
  }
}
