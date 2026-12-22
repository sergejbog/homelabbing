// Fold arrows for tasks with subtasks in Vikunja's List view.
//
// Vikunja 2.9.1 can't do this itself (go-vikunja/vikunja#4716). nginx.conf
// next to this file adds this script to the web app's pages. It only reads
// two markers from Vikunja's HTML: every task row sits in a [data-task-id]
// element, and its subtasks are direct children of that with the class
// "subtask-nested". If an update changes them, the arrows disappear and
// nothing else happens. Folded tasks are remembered per browser.
(() => {
	'use strict'

	const STORAGE_KEY = 'homelab-folded-tasks'

	const load = () => {
		try {
			const ids = JSON.parse(localStorage.getItem(STORAGE_KEY))
			return new Set(Array.isArray(ids) ? ids : [])
		} catch {
			return new Set()
		}
	}

	const save = () => {
		try {
			localStorage.setItem(STORAGE_KEY, JSON.stringify([...folded]))
		} catch {
			// Storage is full or blocked: folding still works until a reload.
		}
	}

	let folded = load()

	// Selecting a range or the whole page includes folded subtasks. Those stay
	// visible while selected, so a bulk edit never changes hidden tasks.
	const style = document.createElement('style')
	style.textContent = `
		[data-fold="closed"] > .subtask-nested:not(:has([data-selected="true"])) { display: none; }
		.fold-toggle {
			display: inline-flex;
			align-items: center;
			gap: .3rem;
			margin-inline-end: .4rem;
			padding: .15rem .45rem;
			border: 0;
			border-radius: 4px;
			background: transparent;
			color: inherit;
			font: inherit;
			font-size: .8rem;
			line-height: 1.2;
			opacity: .75;
			cursor: pointer;
		}
		.fold-toggle:hover, .fold-toggle:focus-visible, [data-fold="closed"] > .task .fold-toggle {
			background: rgba(128, 128, 128, .25);
			opacity: 1;
		}
		.fold-toggle::before {
			content: "";
			width: .65rem;
			height: .65rem;
			background: currentColor;
			clip-path: polygon(0 20%, 100% 20%, 50% 85%);
		}
		[data-fold="closed"] > .task .fold-toggle::before { transform: rotate(-90deg); }
		@media print { .fold-toggle { display: none; } }
	`
	document.head.append(style)

	// A row opens its task on click and Enter, and starts a drag or a
	// selection on press. None of that should happen on the arrow.
	const ROW_EVENTS = ['click', 'keydown', 'keyup', 'pointerdown', 'mousedown', 'touchstart']

	const makeToggle = (row) => {
		const button = document.createElement('button')
		button.type = 'button'
		button.className = 'fold-toggle'
		for (const name of ROW_EVENTS) {
			button.addEventListener(name, event => event.stopPropagation(), {passive: true})
		}
		button.addEventListener('click', () => {
			const id = row.dataset.taskId
			if (!folded.delete(id)) {
				folded.add(id)
			}
			save()
			update()
		})
		return button
	}

	// Only writes what changed, so its own changes don't trigger it forever.
	const setAttribute = (element, name, value) => {
		if (element.getAttribute(name) !== value) {
			element.setAttribute(name, value)
		}
	}

	const update = () => {
		for (const row of document.querySelectorAll('[data-task-id]')) {
			const count = row.querySelectorAll(':scope > .subtask-nested').length
			const text = row.querySelector(':scope > .task > .tasktext')
			let toggle = row.querySelector(':scope > .task .fold-toggle')

			if (count === 0 || !text) {
				toggle?.remove()
				row.removeAttribute('data-fold')
				continue
			}
			if (!toggle) {
				toggle = makeToggle(row)
				text.prepend(toggle)
			}

			const closed = folded.has(row.dataset.taskId)
			const label = `${closed ? 'Show' : 'Hide'} ${count} subtask${count === 1 ? '' : 's'}`
			setAttribute(row, 'data-fold', closed ? 'closed' : 'open')
			setAttribute(toggle, 'aria-expanded', String(!closed))
			setAttribute(toggle, 'aria-label', label)
			setAttribute(toggle, 'title', label)
			if (toggle.textContent !== String(count)) {
				toggle.textContent = String(count)
			}
		}
	}

	let queued = false
	const queueUpdate = () => {
		if (queued) {
			return
		}
		queued = true
		requestAnimationFrame(() => {
			queued = false
			update()
		})
	}

	new MutationObserver(queueUpdate).observe(document.body ?? document.documentElement, {
		childList: true,
		subtree: true,
	})
	// Another tab folded something.
	window.addEventListener('storage', event => {
		if (event.key === STORAGE_KEY) {
			folded = load()
			queueUpdate()
		}
	})
	queueUpdate()
})()
