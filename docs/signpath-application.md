# Applying for SignPath Foundation code signing

Step by step for the repository owner. Items marked "unverified" could not be confirmed against SignPath's current
documentation when this was written; check them on the pages linked.

## Prerequisites

1. The repository is public and uses an OSI-approved license (GPL-3.0-or-later, see `LICENSE`).
2. At least one release is already published in the form that will be signed (the Windows zip on GitHub Releases).
3. The project is documented on its home page and release page, and `docs/code-signing-policy.md` is linked from the
   README and release pages (SignPath requires the section or link titled "Code signing policy").
4. Multi-factor authentication is enabled on your GitHub account, and later on your SignPath account (unverified whether
   it is mandatory for the application, but it is required for approvers).

Conditions: https://signpath.org/terms

## Apply

1. Open https://signpath.org/apply and fill in the form (field names may differ slightly, unverified):
   - Project name: MHFU Meter
   - Repository URL: https://github.com/Freidertp/mhfu-meter
   - Homepage: https://github.com/Freidertp/mhfu-meter
   - License: GPL-3.0
   - Description: Skada-style damage meter overlay for Monster Hunter Freedom Unite running in PPSSPP. Reads emulator
     memory read-only. Windows build with auto-updater.
   - Artifacts to sign: the Windows zip containing `mhfu-meter.exe`, built by
     `.github/workflows/windows-build.yml`
   - Code signing policy URL: https://github.com/Freidertp/mhfu-meter/blob/main/docs/code-signing-policy.md
2. Wait for the answer from SignPath Foundation. They verify project reputation, so expect questions and a delay.

## After approval

1. Install the SignPath GitHub App on the repository (https://github.com/apps/signpath), allowing access to this
   repository. It is used to verify the build origin.
2. In the SignPath web app, open the project created for you and check that the trusted build system "GitHub.com" is
   added to your organization and linked to the project (docs: https://docs.signpath.io/trusted-build-systems/github).
3. Create the artifact configuration (set it as default). The workflow uploads `dist/mhfu-meter/` with
   `actions/upload-artifact`, which stores a zip whose root is the folder content. Sample, signing only our own exe
   (unverified against the current syntax, see https://docs.signpath.io/artifact-configuration/syntax):

   ```xml
   <artifact-configuration xmlns="http://signpath.io/artifact-configuration/v1">
     <zip-file>
       <pe-file path="mhfu-meter.exe" max-matches="1">
         <authenticode-sign>
           <file-metadata-restrictions>
             <product-name>MHFU Meter</product-name>
           </file-metadata-restrictions>
         </authenticode-sign>
       </pe-file>
     </zip-file>
   </artifact-configuration>
   ```

   Qt, Python and other DLLs are left unsigned on purpose: they are not ours (SignPath Foundation terms allow unsigned
   upstream binaries in signed packages). SignPath requires product name and version attributes on signed files:
   `packaging/windows/mhfu-meter.spec` embeds a version resource (ProductName "MHFU Meter", FileVersion and
   ProductVersion = the release number, e.g. 11.0.0.0). You can add `<product-version>` restrictions if you want them
   enforced too.
4. Create the signing policy with slug `release-signing`: certificate from SignPath Foundation, require manual approval
   by you, and set the trusted build system GitHub.com as required origin.
5. Create a CI user in SignPath with submitter permission on that signing policy and generate an API token for it.
6. Set the secret and variables on the repository (run inside a clone, with `gh` logged in):

   ```
   gh secret set SIGNPATH_API_TOKEN --repo Freidertp/mhfu-meter
   gh variable set SIGNPATH_ORGANIZATION_ID --repo Freidertp/mhfu-meter --body "<organization id from the SignPath URL or settings>"
   gh variable set SIGNPATH_PROJECT_SLUG --repo Freidertp/mhfu-meter --body "<project slug>"
   gh variable set SIGNPATH_SIGNING_POLICY_SLUG --repo Freidertp/mhfu-meter --body "release-signing"
   ```

   `gh secret set` prompts for the token so it does not land in the shell history.
7. Push to `main`. In the Windows build run, the step "Sign with SignPath" submits the request and waits. Approve the
   request in the SignPath web app (the workflow waits up to an hour). The run then verifies the signature, re-runs the
   exe smoke test and publishes the release with the SignPath attribution in its notes.
8. If the variables or the token are not set, the workflow skips signing and publishes an unsigned release as before.

Action documentation: https://docs.signpath.io/trusted-build-systems/github
