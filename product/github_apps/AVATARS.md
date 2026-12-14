# Installer badge reconciliation

Catalog and portrait changes trigger a cloud comparison. A daily check catches external changes. The shared integration and installer are excluded. Every agent entry must be a publicly readable 8iops App with its exact numeric ID.

For repairs, isolate a Linux runner in a runner group restricted to this workflow on main. Give it the eighti-avatar-browser label, Go, librsvg2-bin, Python with Pillow and Playwright Chromium. Restrict the 8i-avatar-browser environment to main. Under the runner account, sign into GitHub interactively in Chromium with the dedicated App manager profile at ~/.eighti-avatar-profile outside the checkout. Use a service account assigned only to the relevant Apps. Keep the profile private on encrypted storage. Never export session material to Actions.

Set repository variable EIGHTI_AVATAR_BROWSER to enabled only after enrollment. Dispatch 8i Installer avatar sync. Mismatches are rechecked before upload and after GitHub confirms the update. If GitHub requires renewed authentication, refresh the dedicated profile interactively and rerun. Unset the variable to disable uploads without disabling checks.
