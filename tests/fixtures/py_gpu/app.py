import argparse

import torch


def main():
    ap = argparse.ArgumentParser()
    ap.parse_args()
    device = "cuda" if torch.cuda.is_available() else "cpu"
    print(device)


if __name__ == "__main__":
    main()
