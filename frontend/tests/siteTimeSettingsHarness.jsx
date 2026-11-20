import React from "react";
import { createRoot } from "react-dom/client";
import { MemoryRouter, Routes, Route } from "react-router-dom";
import SiteDetail from "../src/pages/SiteDetail";
import "../src/index.css";
createRoot(document.getElementById("root")).render(<MemoryRouter initialEntries={[`/sites/${window["timeTestSiteId"]}?tab=projects`]}><Routes><Route path="/sites/:id" element={<SiteDetail />} /></Routes></MemoryRouter>);
