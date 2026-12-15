const fs = require("fs");
const express = require("express");
const app = express();
app.get("/", (req, res) => res.send(fs.readFileSync("README.md", "utf8")));
app.listen(3000);
