import "./app.css";
import { mount } from "svelte";
import App from "./App.svelte";
import { start } from "./lib/bridge";

const app = mount(App, { target: document.getElementById("app")! });
start();

export default app;
