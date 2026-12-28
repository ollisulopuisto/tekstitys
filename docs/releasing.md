# Releasing Tekstitys

Releases are calendar-versioned (`vYY.MM.DD.N`) and built by GitHub Actions
for Apple Silicon macOS. Pushing a `v*` tag starts
`.github/workflows/release.yml`, which builds the app and publishes
`Tekstitys-macos-arm64.dmg` to the GitHub release for that tag, with the source
code of the GPL proofreading libraries
(`proofreading-corresponding-sources.tar.gz`) beside it. Keep both on the page.

## Prepare a release

1. Finish the release notes in `CHANGELOG.md`, moving the completed entries
   under a dated version heading and leaving an empty `Unreleased` section.
2. Check the change set and the app's static build checks. The release job
   builds the Rust core, installs the locked Python dependencies, packages
   the PySide app, Orukeet worker, Whisper CLI and runtime libraries, and smoke-tests the packaged Rust core.
3. Commit the release changes and push the branch.
4. Create and push the next calendar tag, for example:

   ```sh
   git tag -a v26.10.26.1 -m "Release v26.10.26.1"
   git push origin v26.10.26.1
   ```

5. Follow the **Release** workflow in GitHub Actions. The job builds the app,
   runs the Mac tests, creates a compressed DMG from `Tekstitys.app` and attaches
   it to the tag's GitHub release. If GitHub has no Mac to give, the run fails
   without a step run, and **Wait for a Mac** starts it again by itself.

## Publish a test version

A test version is offered by the ordinary Check for Updates… to those who turned on
"Offer test versions too". Everyone else's app passes it over.

```sh
gh workflow run release.yml --ref main -f test_version=true
```

It is built, signed, notarized and tested as a release is, from `main` only. Its
number is the latest published release's with the build's own after it, for example
`26.12.26.1.57`, so every later release replaces it. The app and the update window call
it "26.12.26.1 test bc6fd10". Its notes are all that `CHANGELOG.md` has above that
release, so there has to be something there.

The build is published as a pre-release, tagged `test-26.12.26.1.57`. Then the job adds
it, marked, to the `appcast.xml` of the latest release, which is the feed every app
reads. The next release has a feed of its own, without it.

Two things take a test version out of the feed or break it, and publishing a new test
version mends both: running a release's workflow again writes that release's feed anew,
without the test version; and deleting a test version's pre-release leaves the feed
pointing at a download that is gone.

Sparkle never installs an older version. A test version must therefore open and save
the same files as the release: do not publish one that changes the captions file or the
settings so that the release cannot read them.

## Requirements and secrets

The bundled Whisper runtime requires macOS 15 or later, and the app's minimum
system version is set to match. The release workflow signs the app with the
Developer ID Application certificate and enables Hardened Runtime, then signs,
submits, and staples the DMG. Configure these repository Actions secrets:

- `BUILD_CERTIFICATE_BASE64`: base64-encoded Developer ID `.p12` certificate.
- `P12_PASSWORD`: password used when exporting the `.p12` certificate.
- `KEYCHAIN_PASSWORD`: temporary CI keychain password.
- `APPLE_ID`: Apple Developer account email used for notarization.
- `APPLE_APP_PASSWORD`: app-specific password for that Apple ID.

The workflow checks that all five secrets are present before building. Apple
notarization failures stop the release before the DMG artifact is uploaded.

## Local DMG packaging

After building `pyside/dist/Tekstitys.app`, create the same compressed disk
image with:

```sh
cd pyside/dist
mkdir -p installer
ditto Tekstitys.app installer/Tekstitys.app
ln -sfn /Applications installer/Applications
hdiutil create -volname "Tekstitys" -srcfolder installer \
  -ov -format ULMO Tekstitys-macos-arm64.dmg
```
