"use strict";

// plist 5 is ESM-only and exposes named exports. simple-plist loads plist with
// require() and reads parse/build from the default export of a CommonJS module.
const plist = require("plist-upstream");

module.exports = {
  parse: plist.parse,
  parseOpenStep: plist.parseOpenStep,
  parseBinary: plist.parseBinary,
  build: plist.build,
  buildBinary: plist.buildBinary,
};
