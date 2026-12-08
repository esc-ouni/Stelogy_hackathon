import React, { lazy, Suspense } from "react";
import ReactDOM from "react-dom/client";
import { BrowserRouter, Route, Routes } from "react-router-dom";
import { ThemeProvider } from "./theme.jsx";
import { LanguageProvider, useLanguage } from "./i18n.jsx";
import "./styles.css";

const StaffApp = lazy(() => import("./StaffApp.jsx"));
const SignaturePage = lazy(() => import("./SignaturePage.jsx"));
const RequestInvitationPage = lazy(() => import("./RequestInvitationPage.jsx"));

function LoadingPage() {
  const { t } = useLanguage();
  return <main className="page-content" role="status">{t("Loading…")}</main>;
}

ReactDOM.createRoot(document.getElementById("root")).render(
  <React.StrictMode>
    <LanguageProvider>
      <ThemeProvider>
        <BrowserRouter>
          <Suspense fallback={<LoadingPage />}>
            <Routes>
              <Route path="/sign" element={<SignaturePage />} />
              <Route path="/fill" element={<RequestInvitationPage />} />
              <Route path="*" element={<StaffApp />} />
            </Routes>
          </Suspense>
        </BrowserRouter>
      </ThemeProvider>
    </LanguageProvider>
  </React.StrictMode>,
);
