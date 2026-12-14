// Sender API-nøglen (header X-API-Key) med på alle kald, der ændrer noget.
// Åbnes dashboardet på samme maskine som serveren, står nøglen i <meta name="api-key">.
// Ellers spørges der én gang, og nøglen huskes i fanen (sessionStorage).
(function () {
  const meta = document.querySelector('meta[name="api-key"]');
  const STORE = "hotel-api-key";
  const originalFetch = window.fetch.bind(window);

  function key() {
    return (meta && meta.content) || sessionStorage.getItem(STORE) || "";
  }

  function withKey(options) {
    const opts = Object.assign({}, options);
    const headers = new Headers(opts.headers || {});
    if (key()) headers.set("X-API-Key", key());
    opts.headers = headers;
    return opts;
  }

  window.fetch = async function (input, options) {
    const method = ((options && options.method) || "GET").toUpperCase();
    if (method === "GET" || method === "HEAD") return originalFetch(input, options);
    let res = await originalFetch(input, withKey(options));
    if (res.status === 401 && !(meta && meta.content)) {
      const entered = window.prompt("Indtast API-nøglen (API_KEY fra .env):");
      if (entered) {
        sessionStorage.setItem(STORE, entered.trim());
        res = await originalFetch(input, withKey(options));
      }
    }
    return res;
  };
})();
