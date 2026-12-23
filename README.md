# FHIR clinical views

Shows the profiles of a FHIR Implementation Guide in a way clinicians can read: an overview, a data table, a mind map and a form preview filled in from the examples. Use cases can also show their exchange steps.

## Examples

[WEST-A triage](https://build.fhir.org/ig/vadi2/west-a-triage-ig/clinical-views.html), a page listing every profile:

![WEST-A triage data table](docs/west-a-data.png)

![WEST-A triage mind map](docs/west-a-mindmap.png)

![WEST-A triage form preview, filled in from an example](docs/west-a-form.png)

[Swedish base profiles](https://build.fhir.org/ig/HL7Sweden/basprofiler-r4/branches/clinical-views/StructureDefinition-SEBasePatient.html), as a Clinical View tab on the profile's page:

![SE Base Patient data table in the Clinical View tab](docs/se-base-data.png)

![SE Base Patient mind map with all elements](docs/se-base-mindmap.png)

## Usage

To add a Clinical View tab to each profile's page:

1. Build the guide, so its `output/` folder is up to date.
2. From the guide's folder, run:

   ```bash
   python3 path/to/generate.py --output-dir output --ig input/images/clinical-views
   ```

3. Commit what it wrote and rebuild the guide. It writes the views to `input/images/clinical-views`, an include per profile to `input/includes`, and adds that include to each profile's intro.

Rerun it when the profiles change, for example in CI after each build. [WEST-A's `clinical-views` job](https://github.com/vadi2/west-a-triage-ig/blob/main/.github/workflows/build.yml) does this and commits the views when they changed.

Options:

- `--config FILE` adds curated views and wording (see below).
- `--page` also makes a page listing every view: add `{% include clinical-views.html %}` to a page such as `input/pagecontent/clinical-views.md`.
- `-o FILE` without `--ig` writes one standalone HTML page instead. A value set with more codes than the page lists (500) gets its every code in a file in `<page name>-codes/` beside the page (in `codes/` with `--ig`), which the form loads only when that field is first used.
- `--packages DIR` points to the dependency packages if they are not in `~/.fhir/packages`.
- `--lang en,sv` sets the languages, the guide's own first. By default they come from the guide's `i18n-default-lang` and `i18n-lang` parameters.

It needs only Python 3 and works on any STU3 or later guide. It reads the publisher's `output/` folder and the dependency packages.

## What it shows

With no configuration, every profile gets a view with its Must Support elements, the mandatory ones, and the elements that contain them, leaving out those only systems use, such as the resource's id, meta, text and language, which All elements still lists. A profile with no Must Support shows the elements it constrains, not counting one whose documentation alone it changes. Datatypes such as Identifier or CodeableConcept show as one field, with the codes the profile allows and the parts it requires or supports, and a Range as a low and a high value, each with its unit. A group split into slices shows its slices, with the parts of the entries no slice takes in All elements only, and not at all when the slicing is closed. An element that allows several datatypes shows as one field that fits all of them, with the types listed, or as the type slices the profile constrains, of which one is given. An extension on a repeating part gives its cardinality per repetition, e.g. 1..1 per name. An element defined as the same structure as another shows that element's parts. Example values come from the largest example that claims the profile, passing over one that fills far fewer fields than another. A repeating group, such as an observation's components, fills the form once for each repetition in the example.

## Configuration

The `--config` file is JSON, and every key is optional:

| Key | Meaning |
|---|---|
| `title`, `intro` | Page heading and intro |
| `guideName` | Name used in links back to the guide |
| `titlePrefix` | Removed from profile titles, e.g. `UZ Core `, unless that leaves a single word |
| `languages` | Listed on each overview |
| `igUrl` | Base for links into the guide, empty for relative links |
| `autoProfiles` | `false` to show only curated views |
| `profiles` | Settings per profile id: `labels`, `descriptions`, `show`, `hide`, `expand`, `flatten`, `collapsed`, `attach`, `types`, `values`, `example` |
| `views` | Curated views, each with `id`, `title`, `kind` (`profile` or `use-case`), `profile`, overview text, `sections` and `steps` |
| `strings` | Interface wording per language, e.g. `{"sv": {"views": "Vyer"}}` |

Any text can also be a map by language, such as `{"en": "Pulse", "sv": "Puls"}`. The UZ Core [`views.json`](https://github.com/uzinfocom-org/digital-health-ig/blob/clinical-views/scripts/clinical-views/views.json) has full examples.

## Languages

In other languages than the guide's own, the text comes from the translations the guide already has: translation extensions on profiles, value sets and code systems, and code designations. Anything without a translation stays in the original. The interface itself is in English, Chinese (Simplified and Traditional), Czech, Dutch, Finnish, French, German, Italian, Korean, Norwegian Bokmål, Portuguese, Russian, Spanish, Swedish and Uzbek, which covers every language used by the guides published on packages.fhir.org in October and November 2026. All but English are machine translated and need review by a native speaker, though FHIR terms such as Must Support follow the IG Publisher's own translations where it has a fitting one, so they match the rest of the guide. A guide can correct any of the wording with `strings` in its configuration.

## IG Publisher

I'm adding the same views to the IG Publisher as an opt-in feature (not released yet), shown as a Clinical View tab by the base2 template. It is a port of this script and is tested against its output, so the views are the same. To switch a guide over:

1. Use a publisher and template that have the feature.
2. Move the config to `input/clinical-views.json` and set the IG parameter `path-clinical-views` to it, or set `clinical-views` to `true` if there is no config.
3. Remove what the script made: the views folder, the `clinical-view-*.html` includes and their lines in the intros, and the CI job.

The publisher makes only the per-profile tabs, so keep the script if you want the `--page` listing or use-case views.

## Collaboration

I'd love to work on this with others - ideas, feedback, bug reports, translation reviews and pull requests are all welcome. [Open an issue](https://github.com/vadi2/fhir-clinical-views/issues), or email me at [fhir@vadimperetok.in](mailto:fhir@vadimperetok.in).

## License

Apache 2.0, see [LICENSE](LICENSE).
