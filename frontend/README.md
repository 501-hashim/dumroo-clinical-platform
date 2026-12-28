# Research workspace

[Chat source](src/chat.jsx) renders the React conversation, analysis review, follow-ups and Ollama inference details. [Explorer](public/app.js) handles sign-in, dataset changes, filters and exports. FastAPI serves only the public folder at /assets.

The compiled bundle and third-party notices are checked in for offline judging. To rebuild from the repository root:

~~~powershell
npm.cmd ci --prefix frontend
npm.cmd run build --prefix frontend
~~~

Start the FastAPI service as described in the [demo](../README.md). Use the same origin for UI and API. The browser sends the token to FastAPI. Only the backend communicates with loopback Ollama.
