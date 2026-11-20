import React from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router-dom";
import { SettingsView } from "../src/pages/Settings";
import "../src/index.css";
createRoot(document.getElementById("root")).render(<MemoryRouter><main className="mx-auto max-w-7xl p-4 sm:p-8"><SettingsView user={window["settingsTestUser"] || null} /></main></MemoryRouter>);
