import { configureUi, startFit } from '@studioapps/ui';
import { render } from 'preact';
import { App } from './app';
import { BASE } from './base';
import { navigate } from './router';
import { startTheme } from './theme';

configureUi({ navigate, prefsPrefix: 'mb_ui_', basePath: BASE });
startTheme();
// Scaled to the window, like AstrologyStudio's Fit to screen.
startFit();
render(<App />, document.getElementById('app')!);
