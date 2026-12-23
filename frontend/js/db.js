// Local, on-device storage (IndexedDB). Holds the offline queue and the ASHA's own women only.
// Everything here is wiped on sign-out once the queue is empty (see app.js).
const NAME = "asha-saathi";
let dbp;
let codec = null;
export function registerVaultCodec(c) { codec = c; }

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

const seal = async (store, item) => (codec ? codec.seal(store, item) : item);
const unseal = async (store, item) => (codec ? codec.unseal(store, item) : item);

export const rawReadAll = (store) => run(store, "readonly", (s) => s.getAll());
export async function rawReplaceAll(store, list) {
  const d = await open();
  return new Promise((resolve, reject) => {
    const t = d.transaction(store, "readwrite");
    const st = t.objectStore(store);
    st.clear();
    list.forEach((item) => st.put(item));
    t.oncomplete = () => resolve();
    t.onerror = t.onabort = () => reject(t.error);
  });
}

export const kvGet = (k) => run("kv", "readonly", (s) => s.get(k));
export const kvSet = (k, v) => run("kv", "readwrite", (s) => s.put(v, k));
export const kvDel = (k) => run("kv", "readwrite", (s) => s.delete(k));
export const queueAll = async () => {
  const rows = await run("queue", "readonly", (s) => s.getAll());
  const out = [];
  for (const r of rows) out.push(await unseal("queue", r));
  return out.sort((a, b) => a.seq - b.seq);
};
export const queuePut = async (item) => {
  const s = await seal("queue", item);
  return run("queue", "readwrite", (st) => st.put(s));
};
export const queueDel = (id) => run("queue", "readwrite", (s) => s.delete(id));
export const womenAll = async () => {
  const rows = await run("women", "readonly", (s) => s.getAll());
  const out = [];
  for (const w of rows) out.push(await unseal("women", w));
  return out;
};
export const womanGet = async (code) => unseal("women", await run("women", "readonly", (s) => s.get(code)));
export const womanPut = async (w) => {
  const s = await seal("women", w);
  return run("women", "readwrite", (st) => st.put(s));
};
export const womanDel = (code) => run("women", "readwrite", (s) => s.delete(code));
export async function womenReplace(list) {
  const sealed = [];
  for (const w of list) sealed.push(await seal("women", w));
  return rawReplaceAll("women", sealed);
}
export async function wipe() {
  for (const s of ["kv", "queue", "women"]) await run(s, "readwrite", (st) => st.clear());
}
