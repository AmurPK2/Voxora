import { mount } from 'svelte';
import App from './App.svelte';
import { backend } from './api';
import './style.css';

mount(App, { target: document.getElementById('app')!, props: { engine: backend } });
