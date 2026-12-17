// Local, on-device storage (IndexedDB). Holds the offline queue and the ASHA's own women only.
// Everything here is wiped on sign-out once the queue is empty (see app.js).
const NAME = "asha-saathi";
let dbp;

function open() {
  if (!dbp) {
    dbp = new Promise((resolve, reject) => {
      const r = indexedDB.open(NAME, 1);
      r.onupgradeneeded = () => {
        const d = r.result;
        d.createObjectStore("kv");
        d.createObjectStore("queue", { keyPath: "id" });
        d.createObjectStore("women", { keyPath: "code" });
      };
      r.onsuccess = () => resolve(r.result);
      r.onerror = () => reject(r.error);
    });
  }
  return dbp;
}

async function run(store, mode, fn) {
  const d = await open();
  return new Promise((resolve, reject) => {
    const t = d.transaction(store, mode);
    const req = fn(t.objectStore(store));
    t.oncomplete = () => resolve(req ? req.result : undefined);
    t.onerror = () => reject(t.error);
    t.onabort = () => reject(t.error);
  });
}

export const kvGet = (k) => run("kv", "readonly", (s) => s.get(k));
export const kvSet = (k, v) => run("kv", "readwrite", (s) => s.put(v, k));
export const kvDel = (k) => run("kv", "readwrite", (s) => s.delete(k));
export const queueAll = async () => (await run("queue", "readonly", (s) => s.getAll())).sort((a, b) => a.seq - b.seq);
export const queuePut = (item) => run("queue", "readwrite", (s) => s.put(item));
export const queueDel = (id) => run("queue", "readwrite", (s) => s.delete(id));
export const womenAll = () => run("women", "readonly", (s) => s.getAll());
export const womanGet = (code) => run("women", "readonly", (s) => s.get(code));
export const womanPut = (w) => run("women", "readwrite", (s) => s.put(w));
export const womanDel = (code) => run("women", "readwrite", (s) => s.delete(code));
export async function womenReplace(list) {
  // one transaction: readers see the old list or the new list, never a half-empty one
  const d = await open();
  return new Promise((resolve, reject) => {
    const t = d.transaction("women", "readwrite");
    const st = t.objectStore("women");
    st.clear();
    list.forEach((w) => st.put(w));
    t.oncomplete = () => resolve();
    t.onerror = t.onabort = () => reject(t.error);
  });
}
export async function wipe() {
  for (const s of ["kv", "queue", "women"]) await run(s, "readwrite", (st) => st.clear());
}
