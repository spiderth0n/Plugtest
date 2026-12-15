let n = 0;
document.getElementById("b").onclick = () => { n += 1; document.getElementById("n").textContent = n; };
if ("serviceWorker" in navigator) navigator.serviceWorker.register("sw.js");
