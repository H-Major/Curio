// Runs only in the staged Node CLI. The Windows ACLs and all actual stat,
// mkdir, read and write operations remain in force.
"use strict";

const fs = require("node:fs");
const path = require("node:path");
const { syncBuiltinESMExports } = require("node:module");
const { nodeProfile } = require("./plan.json");
const { store, modules } = nodeProfile;

// The session store creates each component from parse(absolute).root.
// Start at its existing private parent instead of probing the host drive.
// Do not reinterpret unrelated paths, relative paths or traversal segments.
const parse = path.parse;
const parent = path.dirname(store) + path.sep;
path.parse = function (file) {
  const result = parse(file);
  if ((file === store || file.startsWith(store + path.sep)) &&
      path.normalize(file) === file) {
    result.root = parent;
  }
  return result;
};

// Node's JS realpath walks inaccessible ancestors. Resolve only the declared
// plugin files directly with the native filesystem API. Never accept redirects.
const realpath = fs.realpathSync;
fs.realpathSync = Object.assign(function (file, options) {
  if (!modules.includes(file)) return realpath(file, options);
  const resolved = realpath.native(file, options);
  if (String(resolved) !== file) throw new Error("Unexpected private module path");
  return resolved;
}, realpath);
syncBuiltinESMExports();

if (nodeProfile.commands.length) require("./stdio.cjs");
