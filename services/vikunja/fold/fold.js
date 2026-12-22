// Two additions to Vikunja's web app. nginx.conf next to this file adds this
// script to its pages.
//
// 1. Fold arrows for tasks with subtasks in the List view. Vikunja 2.9.1
//    can't do this itself (go-vikunja/vikunja#4716). It reads two markers
//    from Vikunja's HTML: every task row sits in a [data-task-id] element,
//    and its subtasks are direct children of that with the class
//    "subtask-nested". Folded tasks are remembered per browser.
// 2. Links in task titles (go-vikunja/vikunja#488). "Read this https://..."
//    and "[Read this](https://...)" show as "Read this" with a button that
//    opens the link. Only the display changes, never the saved title.
//
// If an update changes Vikunja's HTML, the additions disappear and nothing
// else happens.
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
		.title-link {
			display: inline-block;
			margin-inline-start: .4rem;
			padding: .1rem .45rem;
			border-radius: 4px;
			background: rgba(128, 128, 128, .25);
			color: inherit;
			font-size: .8rem;
			line-height: 1.3;
			white-space: nowrap;
		}
		.title-link:hover, .title-link:focus-visible { text-decoration: underline; }
		@media print { .fold-toggle { display: none; } }
	`
	document.head.append(style)

	// A row opens its task on click and Enter, and starts a drag or a
	// selection on press. None of that should happen on the additions.
	const ROW_EVENTS = ['click', 'keydown', 'keyup', 'pointerdown', 'mousedown', 'touchstart']
	const shieldFromRow = (element) => {
		for (const name of ROW_EVENTS) {
			element.addEventListener(name, event => event.stopPropagation(), {passive: true})
		}
	}

	const makeToggle = (row) => {
		const button = document.createElement('button')
		button.type = 'button'
		button.className = 'fold-toggle'
		shieldFromRow(button)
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

	const updateFolds = () => {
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

	// Task titles in the List, Table and Kanban views, the overview and the
	// related tasks. Not the title on the task's own page: that is an editor,
	// and Vikunja would save what is shown there.
	const TITLES = [
		'a.task-link',
		'a.kanban-card__title-link',
		'td a[href*="/tasks/"]',
		'.related-tasks a[href*="/tasks/"]',
	].join()
	const EDITORS = '[contenteditable], .ProseMirror, .tiptap'

	// An address may hold one level of brackets, as on Wikipedia.
	const ADDRESS = String.raw`https?:\/\/(?:[^\s()<>"]|\([^\s()<>"]*\))+`
	const LINK = new RegExp(String.raw`\[([^\]]+)\]\((${ADDRESS})\)|(${ADDRESS})`, 'gi')

	const parseTitle = (title) => {
		const urls = []
		const add = (address) => {
			try {
				urls.push(new URL(address))
				return true
			} catch {
				return false
			}
		}
		const text = title
			.replace(LINK, (match, label, labelled, bare) => {
				if (labelled) {
					return add(labelled) ? label : match
				}
				const address = bare.replace(/[.,;:!?'\]]+$/, '')
				return add(address) ? bare.slice(address.length) : match
			})
			.replace(/\(\s*\)/g, '')
			.replace(/\s+/g, ' ')
			.replace(/[\s:\u2013\u2014-]+$/, '')
			.trim()
		return {text, urls}
	}

	const makeLink = (url, label) => {
		const link = document.createElement('a')
		link.className = 'title-link'
		link.href = url.href
		link.target = '_blank'
		link.rel = 'noopener noreferrer'
		link.draggable = false
		link.title = url.href
		link.textContent = `\u2197 ${label}`
		shieldFromRow(link)
		return link
	}

	// The text node of a title -> what this script made of it. Vikunja keeps
	// using the same node, and writes to it only when the title changes.
	const titles = new Map()

	const updateLinks = () => {
		for (const [node, {links}] of titles) {
			if (!node.isConnected) {
				links.forEach(link => link.remove())
				titles.delete(node)
			}
		}
		for (const title of document.querySelectorAll(TITLES)) {
			if (title.closest(EDITORS)) {
				continue
			}
			for (const node of title.childNodes) {
				const known = titles.get(node)
				if (node.nodeType !== Node.TEXT_NODE || known?.shown === node.nodeValue) {
					continue
				}
				known?.links.forEach(link => link.remove())
				titles.delete(node)

				const {text, urls} = parseTitle(node.nodeValue)
				if (urls.length === 0) {
					continue
				}
				// A title that is only an address keeps it, without https://.
				const shown = text || urls[0].href.replace(/^https?:\/\//, '')
				const links = urls.map(url => makeLink(url, text ? url.hostname.replace(/^www\./, '') : 'Open'))
				node.nodeValue = shown
				;(title.closest('.task-glance-trigger') ?? title).after(...links)
				titles.set(node, {shown, links})
			}
		}
	}

	const update = () => {
		updateFolds()
		updateLinks()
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
		characterData: true,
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
