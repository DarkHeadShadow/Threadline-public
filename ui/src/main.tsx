import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { App } from './App';
import './kit/tokens.css';
import './app.css';
import { applyTheme, loadTheme } from './kit/themes';

applyTheme(loadTheme());
const root = document.getElementById('root');
if (!root) throw new Error('Missing #root');
createRoot(root).render(<StrictMode><App /></StrictMode>);
