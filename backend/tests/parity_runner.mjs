// Reads JSON cases on stdin, prints JSON results from the browser risk engine.
import { assess } from "../../frontend/js/risk.js";
let buf = "";
process.stdin.on("data", (d) => (buf += d));
process.stdin.on("end", () => {
  const cases = JSON.parse(buf);
  process.stdout.write(JSON.stringify(cases.map((c) => assess(c))));
});
