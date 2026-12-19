# ANDAAZ SE frontend

## Setup
```bash
cd frontend
npm install
cp .env.example .env
npm run dev
```
App: http://localhost:5173

## Scripts
- `npm run dev` - start Vite dev server (port 5173)
- `npm run build` - typecheck + production build
- `npm run typecheck` - strict TypeScript check
- `npm run lint` - ESLint
- `npm test -- --run` - Vitest tests
- `npm run gen:api` - generate `src/api/generated/schema.ts` from `../contracts/openapi.json` (requires M2 contract file)

## Notes (M1.1 foundation)
- Mock-first: real backend wiring comes when M2 provides `contracts/openapi.json` and M3 provides fixtures. Do not invent contract shapes.
- `VITE_*` values are public. Never put secrets in frontend env.
- Routes scaffolded: `/`, `/new`, `/jobs/:id`, `/review/:id`, `/recipes/:id`, `/recipes/:id/print`, `/cook/:id`.
