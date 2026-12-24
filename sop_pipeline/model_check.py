"""Run an offline check, optionally downloading only the two public snapshots."""

import argparse

from .local_models import CLASSIFIER, EMBEDDER, EvidenceModels


def download_weights():
    from huggingface_hub import snapshot_download

    for repo in (EMBEDDER, CLASSIFIER):
        snapshot_download(
            repo_id=repo, token=False, max_workers=2,
            allow_patterns=["*.json", "model.safetensors", "spm.model", "vocab.txt"],
        )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--download", action="store_true", help="Fetch missing public files from Hugging Face.")
    args = parser.parse_args(argv)
    if args.download:
        try:
            download_weights()
        except Exception as error:
            print(f"Download failed ({type(error).__name__}). Checking existing files.")
    session = EvidenceModels("auto")
    ready = True
    for repo in (EMBEDDER, CLASSIFIER):
        if repo not in session.models:
            ready = False
            print(f"{repo} unavailable ({session.manifest['unavailable'][repo]}).")
            continue
        try:
            if repo == EMBEDDER:
                session.encode(["A blue cup is on the table."])
            else:
                premise = "The cup is blue."
                positive, negative = session.predict([(premise, premise), (premise, "The cup is not blue.")])
                if (max(positive, key=positive.get) != "entailment"
                        or max(negative, key=negative.get) != "contradiction"):
                    raise ValueError("Unexpected label ordering or prediction")
            print(f"{repo} ready ({session.manifest['revisions'][repo]}).")
        except Exception as error:
            print(f"{repo} inference failed ({type(error).__name__}).")
            ready = False
    if not ready:
        print("Install requirements-semantic.txt and use --download if the model files are missing.")
    return 0 if ready else 1


if __name__ == "__main__":
    raise SystemExit(main())
