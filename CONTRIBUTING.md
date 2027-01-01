# Contributing to LifeSearch Project

Thanks for your interest in contributing! Here are some guidelines to help you get started.

## How to Contribute

- Fork the repository
- Create a new branch (`git checkout -b feature-nome`)
- Commit your changes (`git commit -m 'Add feature'`)
- Push to your fork (`git push origin feature-nome`)
- Open a Pull Request against a new branch, never directly against `main`
- Wait for review and tests before merging; a maintainer approves or requests changes

## Code Style

- Follow PEP8 for Python code
- Use descriptive commit messages
- Run `flake8` before submitting

## Reporting Issues

Use the GitHub Issues tab to report bugs or suggest features. Please include:
- A clear description
- Steps to reproduce
- Screenshots or logs if applicable

## Contact

For major contributions or questions, open an issue or reach out on GitHub: [@pedrogabrielpissarra](https://github.com/pedrogabrielpissarra).

## What we value in updates

LifeSearch runs on the web, including on modest hosting and phones. Contributions should keep it light and fast:

- Prefer simple, readable changes over heavy high-tech rewrites.
- Charts and images must stay lightweight. The default chart DPI is modest on purpose; do not raise it or add heavy graphics that slow report generation.
- New features should work in the browser without long waits, and degrade gracefully when a data source is slow or unavailable.
- Keep the honest data labels: measured, estimated, assumed by user and no data must never be blurred.
- Add or update tests for what you change, and keep the full suite green.
- Describe what each new or changed file does: a short header or docstring at the top explaining what it executes, its inputs and its outputs, so reviewers can follow without guessing.

## Scientific basis

LifeSearch grew out of published papers and established catalogues, and it grows best the same way: together. If you bring a new formula, index or factor, sharing the paper or source behind it helps everyone follow your reasoning and trust the change. Citizen scientists, this project is yours too. Curiosity brought most of us here, and a clear citation is how we turn curiosity into something solid. Speculative ideas have their place as clearly labelled assumptions, never as silent defaults.

And to the professionals reading this: this tool exists for students, for amateur astronomers, for citizen scientists and for anyone doing research who needs a trustworthy way to explore habitability. Your work is what makes that possible. Every paper behind these indexes is yours. Having professionals involved would give this project the credibility those students deserve, and it would mean the world to the people learning from it. If you can spare a look, a correction or a better formulation, you will be teaching far beyond this repository.

Every contribution is credited. Contributors are listed by GitHub in the project contributors graph and in the site footer, and significant scientific contributions will be named in the documentation and release notes.
