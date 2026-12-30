# Local face detector

`face_detection_yunet_2023mar.onnx` is the 232,589-byte YuNet model published by
[OpenCV Zoo](https://github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet).
Its MIT license is included as `YUNET_LICENSE.txt`.

Source download:
https://media.githubusercontent.com/media/opencv/opencv_zoo/main/models/face_detection_yunet/face_detection_yunet_2023mar.onnx

The model runs locally through `opencv-python-headless`. There are no runtime
model downloads, biometric identity embeddings, or external face-recognition
services. It locates faces and five landmarks for original-photo compositing.
OpenAI still receives the full brief, prepared canvas and original reference
images for the generation request and its own content checks.
