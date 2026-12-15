const { clean } = require("./lib/util");

function slugify(text) {
  return clean(text).replace(/\s+/g, "-");
}

function wordCount(text) {
  return clean(text).split(/\s+/).filter(Boolean).length;
}

module.exports = { slugify, wordCount };
