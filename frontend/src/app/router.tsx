import { Navigate, Route, Routes } from "react-router-dom";
import { AppShell } from "../components/AppShell";
import { LandingPage } from "../pages/LandingPage";
import { CookbookPage } from "../pages/CookbookPage";
import { NewRecipePage } from "../pages/NewRecipePage";
import { JobPage } from "../pages/JobPage";
import { ReviewPage } from "../pages/ReviewPage";
import { RecipePage } from "../pages/RecipePage";
import { PrintPage } from "../pages/PrintPage";
import { CookPage } from "../pages/CookPage";
import { NotFoundPage } from "../pages/NotFoundPage";

export function AppRouter() {
  return (
    <Routes>
      <Route path="/" element={<LandingPage />} />
      <Route element={<AppShell />}>
        <Route path="/app" element={<CookbookPage />} />
        <Route path="/new" element={<NewRecipePage />} />
        <Route path="/jobs/:id" element={<JobPage />} />
        <Route path="/review/:id" element={<ReviewPage />} />
        <Route path="/recipes/:id" element={<RecipePage />} />
        <Route path="/cook/:id" element={<CookPage />} />
        <Route path="/home" element={<Navigate to="/" replace />} />
        <Route path="*" element={<NotFoundPage />} />
      </Route>
      <Route path="/recipes/:id/print" element={<PrintPage />} />
    </Routes>
  );
}

