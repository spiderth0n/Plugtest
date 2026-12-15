exports.clean = function (text) {
  return String(text).toLowerCase().replace(/[^a-z0-9\s]/g, "").trim();
};
