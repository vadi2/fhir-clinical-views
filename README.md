# FHIR clinical views

Clinician-facing views of a FHIR Implementation Guide's profiles: overview, data table, mind map, form preview and, for use cases, the exchange steps. They can be a standalone page or a Clinical View tab on each profile's page in the guide.

Examples: the [WEST-A triage guide](https://build.fhir.org/ig/vadi2/west-a-triage-ig/clinical-views.html) and the [Swedish base profiles](https://build.fhir.org/ig/HL7Sweden/basprofiler-r4/branches/clinical-views/StructureDefinition-SEBasePatient.html) (Clinical View tab).

Run it from the guide's folder after a build:

```bash
generate.py --output-dir output --config views.json --ig input/images/clinical-views --page
```

`--ig ASSETS` builds the views into the guide's own pages: it writes the script, the styles and one data file per profile to `ASSETS`, and Jekyll includes to `input/includes` (`--includes` to change it). `{% include clinical-view-<profile-id>.html %}` in a profile's intro adds that profile's data table, mind map and form preview as a Clinical View tab next to the template's Formal Views tabs (the template fixes those tabs in its layout, so the script adds the tab when the page loads; without it the view stays in the intro). The styles are scoped to the views and take the guide's colours from the template. `--page` also writes the `clinical-views.html` include, so that `{% include clinical-views.html %}` in a page such as `input/pagecontent/clinical-views.md` gives a page listing every view, and each profile's tab links to it. Without `--page` there is no such page, and a run removes the include and its data if an earlier run made them. Without `--ig`, `-o FILE` writes a standalone page instead.

`--ig` also removes the files of profiles that are gone and adds the include to the intro of a new profile (creating the intro if there is none). The generated files are meant to be committed, since build.fhir.org builds from the repository, and a CI job can rerun the script after each build and commit the views when they changed, so they follow the profiles without a manual step. [WEST-A's `clinical-views` job](https://github.com/vadi2/west-a-triage-ig/blob/main/.github/workflows/build.yml) does this, checking out this repository at a pinned commit.

`--config` is optional; leave it out to get the default view of every profile. Pass `--packages DIR` (repeatable) when the dependency packages are not in `~/.fhir/packages`, e.g. a private package cache.

It reads only the IG publisher's `output/` folder (snapshots, `expansions.json`, examples, `ImplementationGuide-*.json`) plus the dependency packages in `~/.fhir/packages`, so it works on any FHIR STU3 or later IG. Python 3 standard library only.

Every resource profile gets a view with no configuration. Elements shown are the Must Support ones (extensions included), the elements that contain them, mandatory top-level elements and extensions, and the mandatory parts of shown elements, never prohibited (`0..0`) ones; for a profile with no Must Support at all, the constrained (differential) elements. A shown element with no shown parts lists all of its parts. Datatypes such as Identifier, ContactPoint or CodeableConcept show as one field, with the codes the profile fixes or binds on their parts. Additional (R5 conditional) bindings show with the condition under which they apply. Complex extensions show their sub-extensions. Example values come from the largest instance, standalone or a Bundle entry, whose `meta.profile` names the profile; in a use case, a section from another profile shows the instance the main example references (or, for a section with no `element`, an instance that references the main example), or no example when there is none.

## Configuration

The `--config` file, `views.json` by convention, is JSON and all its keys are optional.

| Key | Meaning |
|---|---|
| `title`, `intro` | Page heading and intro text |
| `guideName` | Name used in "Open in the ..." links and the version badge |
| `titlePrefix` | Removed from profile titles, e.g. `UZ Core ` |
| `languages` | Listed on each overview |
| `igUrl` | Base for links into the guide; empty means relative links |
| `autoProfiles` | `false` to show curated views only (same as `--no-auto`) |
| `profiles` | Per-profile settings shared by every view, keyed by profile id |
| `views` | Curated views, shown as tabs ahead of the profile picker |

Per-profile settings: `labels`, `descriptions` (element id to text), `show`, `hide`, `expand`, `flatten`, `collapsed`, `attach`, `types`, `values`, `example`. A `types` value is one of `text`, `coded`, `id`, `quantity`, `count`, `decimal`, `ratio`, `date`, `datetime`, `time`, `period`, `bool` or `link`.

A view has `id`, `title`, `sub`, `icon`, `kind` (`profile` for one profile, `use-case` for a use case), `profile`, overview text (`concept`, `description`, `purpose`, `use`, `misuse`, `keywords`), optional `sections` to group elements, `coverage` (more profiles whose elements must all be placed), `profiles` overrides (merged into the shared settings) and `steps` for the exchange view. The UZ Core guide's [`views.json`](https://github.com/uzinfocom-org/digital-health-ig/blob/clinical-views/scripts/clinical-views/views.json) has worked examples of both kinds.

The labels and descriptions above may be one text, or a map from language to text such as `{"en": "Pulse", "sv": "Puls"}`, as may the overview text, `title`, `intro` and step text. `strings` overrides the interface wording per language, e.g. `{"sv": {"views": "Vyer"}}`; the keys are those of the `I18N` table in `template.html`.

## Languages

The views are built in every language the guide lists in its `i18n-default-lang` and `i18n-lang` parameters, or in the languages `--lang` gives, the guide's own first. In another language than the guide's own, the text comes from the translation extensions (`http://hl7.org/fhir/StructureDefinition/translation`) on the profiles, value sets and code systems and from the `designation`s of codes, so the views show the translations the guide already has: a profile's title and description, an element's short text as its label (when the profile gives no label and the translation differs from the original), its definition as the description, and the displays of its codes. Text with no translation, and the wording the script makes up itself, such as labels made from element names, stays in the original.

The interface (view names, buttons, hints) is translated by the script in the page for English, Swedish, Russian and Uzbek, picked by the data's language or else the page's `<html lang>`; other languages fall back to English unless `strings` gives them.

Without `--ig` there is one standalone page per language: `-o` for the guide's own language and, for each other one, `-o` with the language before the extension (`clinical-views.sv.html`). With `--ig` the guide's own language goes to `ASSETS/<id>.js` as before and every other one to `ASSETS/<lang>/<id>.js`; the includes then pick the data of the page's language when it loads.

## Moving to the IG Publisher

The IG Publisher can build the same views itself (an opt-in feature that is not in a released publisher yet), with the base2 template showing them as a Clinical View tab on each profile's page. Its code is a port of this script and its tests are this script's output on the same fixtures, so a guide gets the same views either way. Until a guide's publisher and template have the feature, this script is the way to have the views; after that it is a choice, and the script stays useful for standalone pages, for the page with every profile and for use-case views, which the publisher does not make.

To move a guide from the script to the publisher:

1. Use a publisher and a template with the feature: the base2 template or one based on it, released or pinned to a version that has the Clinical View tab.
2. Move `views.json` into `input/` (the publisher only reads configuration from there, so that a watch build rebuilds when it changes) and add `path-clinical-views` with its path to the IG's parameters, e.g. `input/clinical-views.json`, or just `clinical-views` with `true` when there is no configuration. In an R5 guide these codes are not yet in the HL7 tools code system, so the publisher warns that they are unknown.
3. Remove what the script made: the `--ig` assets folder (e.g. `input/images/clinical-views/`), the `clinical-view-*.html` and `clinical-views.html` includes and their `{% include %}` lines in the profiles' intros, and the CI job that reran the script.
4. Decide about the page listing every view and the use-case views, which the script makes only with `--page`: the publisher gives each profile's page its view only, so keep `clinical-views.md` with the script run for it alone, or drop it and the links to it.
5. Build both ways once and compare the tabs: the views should match, except that the publisher's tab is part of the template rather than added when the page loads.

Going back is the same steps in reverse: remove the parameter, run the script with `--ig` and the configuration where it was, and put the includes back. The configuration file is the same for both.

## License

Apache 2.0, see [LICENSE](LICENSE).
