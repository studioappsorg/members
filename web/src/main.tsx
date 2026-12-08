import { configureUi } from '@studioapps/ui';
import { render } from 'preact';
import { App } from './app';
import { BASE } from './base';
import { navigate } from './router';
import { startTheme } from './theme';

configureUi({ navigate, prefsPrefix: 'mb_ui_', basePath: BASE });
startTheme();
render(<App />, document.getElementById('app')!);
