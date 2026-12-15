FROM nvidia/cuda:12.2.0-runtime-ubuntu22.04
RUN apt-get update && apt-get install -y ffmpeg libsndfile1
EXPOSE 7860
CMD ["serve"]
