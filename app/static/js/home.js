/**
 * Fine Finishes Books' front page and short menu.
 *
 * The front page is for entering things: the everyday jobs in the order the
 * work happens (estimate, invoice, receive payment, deposit), one click each.
 * Company Snapshot, the original's front page, moves to #/snapshot. The menu
 * shows the pages used every day; the rest are under "Show the full menu".
 *
 * All of it is off unless <html> carries data-entry-home, which
 * fine_finishes/brand.py adds when this copy is built. The source without it
 * is the original's, so a new SlowBooks Pro release merges in cleanly.
 */
const HomePage = {
    MENU_KEY: 'slowbooks-menu-full',

    // the pages the short menu keeps (a nav-link's data-page)
    SHORT_MENU: ['dashboard', 'customers', 'jobs', 'invoices', 'estimates', 'payments', 'vendors', 'bills', 'expenses',
        'banking', 'deposits', 'cc-charges', 'items', 'reports', 'settings'],

    on() { return document.documentElement.hasAttribute('data-entry-home'); },

    // name: put in the company's own words where it is drawn (Terms.text).
    // do: opens the form. see: the list's page. write: only enters things.
    MONEY_IN: [
        { id: 'estimate', name: 'Estimate', note: 'Price a job', do: 'EstimatesPage.showForm()', see: '#/estimates' },
        { id: 'invoice', get name() { return T('Invoice'); }, note: 'Bill the customer', do: 'InvoicesPage.showForm()', see: '#/invoices' },
        { id: 'payment', name: 'Receive Payment', note: 'A check or card came in', do: 'PaymentsPage.showForm()', see: '#/payments' },
        { id: 'deposit', name: 'Make Deposit', note: 'Take it to the bank', go: '#/deposits' },
    ],
    MONEY_OUT: [
        { id: 'bill', name: 'Enter Bill', note: 'You pay it later', do: 'BillsPage.showForm()', see: '#/bills' },
        { id: 'paybill', name: 'Pay Bills', note: 'Pay what you owe', do: 'BillsPage.showPayForm()' },
    ],
    PAID_NOW: [
        { id: 'check', name: 'Write Check', note: 'A check with no bill behind it', do: 'ExpensesPage.showForm(null, { check: true })', see: '#/expenses' },
        { id: 'expense', name: 'Enter Expense', note: 'Already paid: check, cash, debit', do: 'ExpensesPage.showForm()', see: '#/expenses' },
        { id: 'charge', name: 'Card Charge', note: 'Put on a credit card', do: 'ExpensesPage.showForm(null, { card: true })', see: '#/expenses' },
    ],
    LOOK_UP: [
        { id: 'jobs', get name() { return T('Jobs'); }, go: '#/jobs', add: 'JobsPage.showForm()', what: 'job' },
        { id: 'customers', get name() { return T('Customers'); }, go: '#/customers', add: 'CustomersPage.showForm()', what: 'customer' },
        { id: 'vendors', name: 'Vendors & Subs', go: '#/vendors', add: 'VendorsPage.showForm()', what: 'vendor' },
        { id: 'items', name: 'Items', go: '#/items', add: 'ItemsPage.showForm()', what: 'item' },
        { id: 'banking', name: 'Bank Accounts', go: '#/banking' },
        { id: 'reports', name: 'Reports', go: '#/reports' },
    ],

    async render() {
        const n = await HomePage._waiting();
        const steps = (list) => list.map((s, i) => (i ? '<li class="home-arrow" aria-hidden="true"></li>' : '') + HomePage._step(s, n[s.id])).join('');
        return `
            <div class="page-header"><h2>What do you need to do?</h2>
                <a class="btn btn-sm btn-secondary" href="#/snapshot">Company Snapshot</a></div>
            <div class="home">
                <section aria-labelledby="home-in"><h3 id="home-in">Money coming in</h3><ol class="home-steps">${steps(HomePage.MONEY_IN)}</ol></section>
                <div class="home-pair">
                    <section aria-labelledby="home-out"><h3 id="home-out">Bills to pay later</h3><ol class="home-steps">${steps(HomePage.MONEY_OUT)}</ol></section>
                    <section aria-labelledby="home-now"><h3 id="home-now">Already paid</h3><ul class="home-steps home-steps--gap">${HomePage.PAID_NOW.map(s => HomePage._step(s)).join('')}</ul></section>
                </div>
                <section aria-labelledby="home-look"><h3 id="home-look">Look something up</h3><ul class="home-look">${HomePage.LOOK_UP.map(s => `
                    <li class="home-item"><a class="home-item__go" href="${s.go}">${escapeHtml(Terms.text(s.name))}</a>${s.add ? `<button type="button" class="home-item__add" data-write onclick="${s.add}" aria-label="New ${s.what}">+ New</button>` : ''}</li>`).join('')}</ul></section>
            </div>`;
    },

    _step(s, waiting) {
        const inner = `<span class="home-step__label">${escapeHtml(Terms.text(s.name))}</span>
            <span class="home-step__note">${escapeHtml(Terms.text(s.note))}</span>
            ${waiting ? `<span class="home-step__wait">${escapeHtml(waiting)}</span>` : ''}`;
        return `<li class="home-step" data-step="${s.id}">
            ${s.go ? `<a class="home-step__go" href="${s.go}">${inner}</a>`
                : `<button type="button" class="home-step__go" data-write onclick="${s.do}">${inner}</button>`}
            ${s.see ? `<a class="home-step__see" href="${s.see}" aria-label="See all: ${escapeHtml(Terms.text(s.name))}">See all</a>` : ''}
        </li>`;
    },

    // what is waiting at a step. A count that can't be read is left off: the
    // buttons matter more than the reminders.
    async _waiting() {
        const [cards, pending] = await Promise.all([
            API.get('/dashboard/data?ids=receivables,payables').catch(() => ({})),
            API.get('/deposits/pending').catch(() => []),
        ]);
        const late = (c) => { const k = c && Number(c.overdue_count); return k > 0 ? `${k} past due` : ''; };
        const wait = Array.isArray(pending) ? pending.length : 0;
        return {
            invoice: late(cards && cards.receivables),
            paybill: late(cards && cards.payables),
            deposit: wait ? `${wait} waiting to deposit` : '',
        };
    },

    // After Receive Payment (payments.js save): money on the Make Deposits
    // list leads to that next step. The list itself is asked: a payment kept
    // for deposit can be off it, netted against an older deposit that names no
    // payments (imported books have them). False when there is nothing to
    // offer, and in the original: the caller then says "Payment recorded".
    async offerDeposit(payment) {
        if (!HomePage.on() || !payment || payment.deposit_to_account_id) return false;
        const waiting = await API.get('/deposits/pending').catch(() => []);
        if (!Array.isArray(waiting) || !waiting.some(p => p.payment_id === payment.id)) return false;
        toastAction('Payment recorded. It is waiting to be deposited.', 'Make deposit', () => { location.hash = '#/deposits'; },
            12000, 'Later', { posted: true });
        return true;
    },

    // ---- the short menu --------------------------------------------------------
    _full() { try { return localStorage.getItem(HomePage.MENU_KEY) === '1'; } catch (e) { return false; } },

    setupMenu() {
        const bar = $('#sidebar'), list = $('#sidebar .nav-links');
        if (!bar || !list || $('#menu-more')) return;
        const home = list.querySelector('.nav-link[data-page="dashboard"]');
        if (home) {
            home.lastChild.textContent = ' Home';
            home.parentElement.insertAdjacentHTML('afterend', `<li><a href="#/snapshot" class="nav-link" data-page="snapshot">
                <span class="nav-icon" aria-hidden="true">&#9650;</span> Company Snapshot</a></li>`);
        }
        list.querySelectorAll('.nav-link[data-page]').forEach(a => {
            a.parentElement.classList.toggle('nav-more', !HomePage.SHORT_MENU.includes(a.dataset.page));
        });
        list.querySelectorAll('.nav-section').forEach(head => {
            let li = head.nextElementSibling, any = false;
            for (; li && !li.classList.contains('nav-section'); li = li.nextElementSibling) if (!li.classList.contains('nav-more')) any = true;
            head.classList.toggle('nav-more', !any);
        });
        const btn = document.createElement('button');
        btn.type = 'button';
        btn.id = 'menu-more';
        btn.className = 'menu-more';
        btn.addEventListener('click', () => {
            const full = !HomePage._full();
            try { localStorage.setItem(HomePage.MENU_KEY, full ? '1' : '0'); } catch (e) { /* this page load only */ }
            HomePage._showMenu(full);
        });
        list.insertAdjacentElement('afterend', btn);
        HomePage._showMenu(HomePage._full());
    },

    _showMenu(full) {
        $('#sidebar').classList.toggle('menu-short', !full);
        const btn = $('#menu-more');
        btn.setAttribute('aria-expanded', full ? 'true' : 'false');
        btn.textContent = full ? 'Show the short menu' : 'Show the full menu';
    },

    start() {
        if (!HomePage.on()) return;
        App.routes['/snapshot'] = { page: 'snapshot', label: 'Company Snapshot', render: App.routes['/'].render };
        App.routes['/'] = { page: 'dashboard', label: 'Home', render: () => HomePage.render() };
        document.addEventListener('DOMContentLoaded', () => HomePage.setupMenu());
    },
};
HomePage.start();
