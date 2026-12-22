"use strict";

// Packages that depend on Zod 3 import the v3 API from the package root.
// Zod 4.6.6 keeps that API at zod/v3 and includes the security fix.
module.exports = require("zod-upstream/v3");
