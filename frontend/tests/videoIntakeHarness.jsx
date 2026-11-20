// Isolated browser test entry. Not included in the production entry/build.
import React from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter } from "react-router-dom";
import SiteProjectsTab from "../src/components/sites/SiteProjectsTab";
import "../src/index.css";
createRoot(document.getElementById("root")).render(<MemoryRouter><main className="mx-auto max-w-6xl p-6"><SiteProjectsTab site={window["intakeTestSite"]} /></main></MemoryRouter>);
