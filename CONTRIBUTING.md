# Contributing to EasyRGB

You can help without writing code. Issues and pull requests are welcome in English or Portuguese.

## Test your hardware

Install EasyRGB, try a color and an effect on each device, then fill in a
[hardware test report](../../issues/new?template=hardware-test.yml). Reports about devices that work are useful too.

## Report a problem

Use the same [report](../../issues/new?template=hardware-test.yml) and say what you did and what you saw. The output of
`EasyRGB.exe diagnostico` helps a lot. If it worked and then broke, attach `app/diag.log` from the EasyRGB folder and
tell us roughly when it happened.

## Share a look or a translation

- Post your palette with the [share a look form](../../issues/new?template=share-look.yml). The
  [gallery](GALLERY.md) has examples.
- For a new language, follow "Add a language" in [`AGENTS.md`](AGENTS.md) and open a pull request with the file from
  `app/lang/`.

## Send code

1. For anything bigger than a small fix, open an issue first so we can agree on the idea.
2. Run EasyRGB from source with `EasyRGB.bat`. The code conventions are at the end of [`AGENTS.md`](AGENTS.md).
3. Run the tests. They don't need RGB hardware:

   ```bash
   python -m unittest discover -s tests -v
   ```

4. Open a pull request that says what changed and which devices you tried it on.

## License of contributions

EasyRGB is licensed under [GPL-3.0-or-later](LICENSE), with the author credit terms in [`NOTICE`](NOTICE). By sending a
contribution you agree to license it under the same terms. You keep the copyright on what you wrote.
